import type {StoreApi} from 'zustand'
import type {AppState} from '../store'
import type {MissionApi} from '../api'
import type {Candidate,DataMode,MissionConfig,OptimizationPreferences,RouteSelection} from '../types'
import {activeRoute,chooseRoute,errorMessage,weatherChange} from '../domain/mission'
import {WORKBENCH_MODELS} from '../domain/models'
export class MissionController {
  private generation=0
  private revealAfterPlan=false
  private refreshAfterPlan=false
  private retryOperation:(()=>Promise<void>)|null=null
  private modePositions=new Map<DataMode,Pick<MissionConfig,'hour'|'start'|'goal'>>()
  private requests=new Map<string,AbortController>()
  constructor(private store:StoreApi<AppState>,private api:MissionApi){}
  private channel(key:string) {
    this.requests.get(key)?.abort()
    const controller=new AbortController();this.requests.set(key,controller)
    const generation=this.generation
    return {signal:controller.signal,current:()=>!controller.signal.aborted&&generation===this.generation}
  }
  cancel(){this.generation++;this.requests.forEach(c=>c.abort());this.requests.clear()}
  retry(){if(this.store.getState().error?.includes('任务已过期'))void this.plan(false,true);else if(this.retryOperation)void this.retryOperation();else void this.plan(false,true)}
  showResults(){this.store.setState({panel:'routes',resultsRevision:this.store.getState().resultsRevision+1})}
  toggleWeatherPlayback(firstHour:number,atEnd:boolean) {
    const state=this.store.getState()
    if(state.weatherPlaying){this.store.setState({weatherPlaying:false});return}
    if(state.planning||state.replanning||state.error)return
    if(atEnd)this.seekWeather(firstHour,{revealResult:false})
    this.store.setState({weatherPlaying:true,playing:false})
    this.showResults()
  }
  switchMode(mode:DataMode) {
    const config=this.store.getState().config
    if(mode===config.mode)return
    this.modePositions.set(config.mode,{hour:config.hour,start:config.start,goal:config.goal})
    const sameGrid=(mode==='DEMO_SYNTHETIC')===(config.mode==='DEMO_SYNTHETIC')
    const position=this.modePositions.get(mode)??{hour:0,start:sameGrid?config.start:{row:2,col:2},goal:sameGrid?config.goal:{row:mode==='DEMO_SYNTHETIC'?22:18,col:mode==='DEMO_SYNTHETIC'?22:18}}
    this.configure({...config,...position,mode})
  }
  latestWeather() {
    const config=this.store.getState().config
    if(config.mode!=='LIVE_FORECAST')return
    if(config.hour===0){void this.plan(true,true);return}
    this.configure({...config,hour:0},{keepScene:true,refreshWeather:true,revealResult:true})
  }
  configure(config:MissionConfig,{keepScene=false,keepWeatherPlayback=false,revealResult=false,refreshWeather=false,keepDecision=false}={}) {
    config={...config,...WORKBENCH_MODELS}
    if(!keepDecision)delete config.decision_time
    const previous=this.store.getState().config
    this.cancel()
    this.retryOperation=null
    this.revealAfterPlan=revealResult
    this.refreshAfterPlan=refreshWeather
    this.store.setState({config,taskDraft:keepScene&&this.store.getState().taskDraft?{...this.store.getState().taskDraft!,hour:config.hour}:null,
      ...(config.budget_enabled!==previous.budget_enabled?{preferredRoute:config.budget_enabled?'budget':'robust',riskLayer:config.budget_enabled?'scenario':'risk'}:{}),
      ...(this.store.getState().riskLayer==='rain_probability'&&(!config.budget_enabled||config.scenario_model!=='trajectory'||config.precipitation_model!=='hurdle'||config.mode==='DEMO_SYNTHETIC')?{riskLayer:config.budget_enabled?'scenario':'risk'}:{}),
      ...(!keepScene?{mission:null,risk:null,baseRisk:null,eventRisk:null,explanation:null,weatherChange:null,replanned:null,stableDecision:null,stableHistory:[],eventMetadata:null}:{}),selectedSegment:null,
      ...(!keepWeatherPlayback?{weatherPlaying:false}:{}),
      optimization:null,optimizationOpen:false,progress:0,playing:false,error:null,notice:null,planning:false,optimizing:false,replanning:false,explaining:false})
  }
  seekWeather(hour:number,{revealResult=true}={}) {
    const state=this.store.getState()
    if(hour===state.config.hour){if(revealResult&&state.mission&&!state.planning)this.showResults();return}
    this.configure({...state.config,hour},{keepScene:true,keepWeatherPlayback:!revealResult,revealResult})
  }
  async plan(refresh=false,revealResult=false) {
    this.cancel()
    const showResults=revealResult||this.revealAfterPlan
    refresh=refresh||this.refreshAfterPlan
    // Keep the intent until a result commits, including an interrupted/restarted request.
    this.revealAfterPlan=showResults
    this.refreshAfterPlan=refresh
    this.retryOperation=()=>this.plan(refresh,showResults)
    const task=this.channel('plan'),{config,preferredRoute,mission:previous}=this.store.getState()
    this.store.setState({planning:true,error:null,notice:null,selectedSegment:null,playing:false,
      ...(showResults?{weatherPlaying:false}:{}),
      optimizing:false,replanning:false,explaining:false})
    try {
      const mission=await this.api.plan(config,task.signal,refresh)
      if(!task.current())return
      const selected=chooseRoute(mission,preferredRoute),route=activeRoute(mission,null,selected)
      const [risk,explanation]=await Promise.allSettled([
        this.api.risk(mission.mission_id,task.signal),route?this.api.explain(route.route_id,task.signal):Promise.resolve(null)])
      if(!task.current())return
      this.revealAfterPlan=false
      this.refreshAfterPlan=false
      this.store.setState({mission,selectedRoute:selected,weatherChange:weatherChange(previous,mission,selected),eventRisk:null,risk:risk.status==='fulfilled'?risk.value:null,baseRisk:risk.status==='fulfilled'?risk.value:null,
        replanned:null,eventMetadata:null,stableDecision:null,stableHistory:[],progress:0,seekTarget:0,seekRevision:this.store.getState().seekRevision+1,
        explanation:explanation.status==='fulfilled'?explanation.value:null,planning:false,
        ...(showResults?{panel:'routes',resultsRevision:this.store.getState().resultsRevision+1}:{}),
        ...(risk.status==='rejected'?{weatherPlaying:false}:{}),
        notice:risk.status==='rejected'?'航线已生成。气象图层加载失败，重新生成可重试。':explanation.status==='rejected'?'航线已生成，风险分析加载失败。':null})
    }catch(error){if(task.current())this.store.setState({planning:false,weatherPlaying:false,error:errorMessage(error)})}
  }
  async select(selected:RouteSelection) {
    const state=this.store.getState(),route=activeRoute(state.mission,state.replanned,selected)
    if(!route||state.planning||state.replanning)return
    const task=this.channel('explain')
    this.store.setState({selectedRoute:selected,...(selected!=='replanned'?{preferredRoute:selected}:{}),risk:selected==='replanned'?state.eventRisk:state.baseRisk,
      ...(selected!=='replanned'?{visibleRoutes:{...state.visibleRoutes,[selected]:true}}:{}),
      selectedSegment:null,explanation:null,explaining:true,playing:false,progress:0,seekTarget:0,seekRevision:state.seekRevision+1})
    try{const explanation=await this.api.explain(route.route_id,task.signal);if(task.current())this.store.setState({explanation,explaining:false})}
    catch(error){if(task.current())this.store.setState({explaining:false,notice:errorMessage(error)})}
  }
  async optimize(prefs:OptimizationPreferences) {
    this.retryOperation=()=>this.optimize(prefs)
    const task=this.channel('optimize'),config=this.store.getState().config
    this.store.setState({optimizing:true,error:null,optimization:null,weatherPlaying:false,playing:false})
    try{const result=await this.api.optimize(config,prefs,task.signal);if(task.current())this.store.setState({optimization:result,optimizing:false})}
    catch(error){if(task.current())this.store.setState({optimizing:false,error:errorMessage(error)})}
  }
  apply(candidate:Candidate) {
    if(!candidate.feasible)return
    const state=this.store.getState()
    this.store.setState({preferredRoute:state.config.budget_enabled?'budget':'robust'})
    this.configure({...state.config,altitude_m:candidate.altitude_m,hour:candidate.hour,optimized:true,decision_time:state.optimization?.decision_time},{revealResult:true,keepDecision:true})
  }
  async replan() {
    const state=this.store.getState()
    if(state.planning||state.replanning)return
    if(state.config.budget_enabled&&state.mission?.routes.budget&&(state.selectedRoute==='budget'||state.selectedRoute==='replanned')){await this.stableUpdate(true);return}
    if(!state.mission||state.config.mode!=='DEMO_SYNTHETIC')return
    const method=state.selectedRoute==='direct'||state.selectedRoute==='replanned'||state.selectedRoute==='budget'?'robust':state.selectedRoute
    if(!state.mission.routes[method]?.feasible)return
    this.retryOperation=()=>this.replan()
    this.cancel()
    const task=this.channel('replan')
    this.store.setState({replanning:true,explaining:false,optimizing:false,error:null,playing:false,weatherPlaying:false})
    try {
      const result=await this.api.replan(state.mission.mission_id,method,state.progress,task.signal)
      if(!task.current())return
      const [explanation]=await Promise.allSettled([this.api.explain(result.route.route_id,task.signal)])
      if(!task.current())return
      this.store.setState({replanned:result.route,risk:result.risk_field,eventRisk:result.risk_field,selectedRoute:'replanned',selectedSegment:null,
        progress:0,seekTarget:0,seekRevision:this.store.getState().seekRevision+1,explanation:explanation.status==='fulfilled'?explanation.value:null,replanning:false,panel:'routes',resultsRevision:this.store.getState().resultsRevision+1,
        notice:explanation.status==='rejected'?'更新航线已应用，风险分析加载失败。':result.triggered?'天气事件已触发，更新路线已应用':'天气已更新，保留当前航线'})
    }catch(error){if(task.current())this.store.setState({replanning:false,error:errorMessage(error)})}
  }
  async stableUpdate(event=false,switchCost=30) {
    const state=this.store.getState()
    if(!state.mission||state.planning||state.replanning)return
    if(state.stableHistory.length&&state.selectedRoute!=='replanned') {
      this.store.setState({notice:'选择更新后的航线，检查剩余航段。'})
      return
    }
    this.retryOperation=()=>this.stableUpdate(event,switchCost)
    this.cancel()
    const task=this.channel('stable-update')
    this.store.setState({replanning:true,optimizing:false,explaining:false,error:null,playing:false,weatherPlaying:false})
    try {
      const result=await this.api.stableUpdate(state.mission.mission_id,state.progress,event,switchCost,task.signal)
      if(!task.current())return
      const [explanation]=await Promise.allSettled([result.route?this.api.explain(result.route.route_id,task.signal):Promise.resolve(null)])
      if(!task.current())return
      this.store.setState({replanned:result.route,risk:result.risk_field,eventRisk:result.risk_field,eventMetadata:result.metadata,
        stableDecision:result.decision,stableHistory:result.history,selectedRoute:'replanned',selectedSegment:null,
        panel:'routes',resultsRevision:this.store.getState().resultsRevision+1,
        progress:0,seekTarget:0,seekRevision:this.store.getState().seekRevision+1,explanation:explanation.status==='fulfilled'?explanation.value:null,replanning:false,
        notice:result.decision.reason+(explanation.status==='rejected'?'；更新航线已应用，风险分析加载失败。':'')})
    }catch(error){if(task.current())this.store.setState({replanning:false,error:errorMessage(error)})}
  }
}
