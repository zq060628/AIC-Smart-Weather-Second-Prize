import {
  Cartesian2,Cartesian3,ClockRange,Color,CustomDataSource,EllipsoidTerrainProvider,Entity,
  HeadingPitchRange,ImageMaterialProperty,JulianDate,LabelStyle,NearFarScalar,OpenStreetMapImageryProvider,
  PolylineArrowMaterialProperty,PolylineDashMaterialProperty,Rectangle,SampledPositionProperty,ScreenSpaceEventType,
  TimeInterval,TimeIntervalCollection,VelocityOrientationProperty,Viewer,BoundingSphere,ConstantProperty
} from 'cesium'
import type {CameraMode,MissionResult,RiskField,RiskLayer,RouteData,RouteMethod,RouteSelection} from '../types'
import {activeRoute,routeFractions,windDestination} from '../domain/mission'
import {LayerRegistry} from './LayerRegistry'
import {fieldColor} from '../domain/fieldDisplay'
const colors:Record<RouteMethod,string>={direct:'#9aa8b8',shortest:'#e6e6cf',weather:'#43d7a0',robust:'#65caff',budget:'#f0c57d'}
type Callbacks={onSegment:(index:number)=>void;onProgress:(fraction:number)=>void;onError:(message:string)=>void}
function texture(field:RiskField,layer:RiskLayer) {
  const canvas=document.createElement('canvas');canvas.width=field.cols*12;canvas.height=field.rows*12
  const ctx=canvas.getContext('2d')!
  for(const cell of field.cells) {
    ctx.fillStyle=fieldColor(cell,layer)
    ctx.fillRect(cell.col*12,(field.rows-1-cell.row)*12,12,12)
  }
  return canvas
}
export class SceneController {
  readonly viewer:Viewer
  private layers=new LayerRegistry<CustomDataSource>()
  private sources:Record<string,CustomDataSource>={}
  private routeEntities=new Map<RouteMethod,Entity>()
  private route:RouteData|null=null
  private routeId=''
  private field:RiskField|null=null
  private mission:MissionResult|null=null
  private altitude=80
  private uav:Entity|undefined
  private start=JulianDate.now()
  private duration=30
  private cameraMode:CameraMode='overview'
  private lastTick=0
  private removeTick:()=>void
  fieldBuilds=0
  routeBuilds=0
  constructor(container:HTMLDivElement,private callbacks:Callbacks) {
    this.viewer=new Viewer(container,{
      animation:false,timeline:false,baseLayer:false,terrainProvider:new EllipsoidTerrainProvider(),
      baseLayerPicker:false,geocoder:false,homeButton:false,sceneModePicker:false,navigationHelpButton:false,
      fullscreenButton:false,infoBox:false,selectionIndicator:false,shadows:false,shouldAnimate:false,
      // Image materials enqueue their canvas on one frame and upload it on the
      // next. Entity geometry also becomes ready asynchronously. Keep the
      // capped render loop running so neither stage waits for another UI click.
      requestRenderMode:false,scene3DOnly:true,
      useBrowserRecommendedResolution:false,msaaSamples:4
    })
    const v=this.viewer
    // Let Cesium follow the current display pixel ratio on resize/zoom. A fixed
    // inverse-DPR scale under-renders the canvas and blurs every route and label.
    v.targetFrameRate=30;v.resolutionScale=1
    v.scene.globe.baseColor=Color.fromCssColorString('#132938')
    v.scene.backgroundColor=Color.fromCssColorString('#0a1824')
    v.scene.globe.enableLighting=false
    v.scene.screenSpaceCameraController.minimumZoomDistance=60
    const imagery=new OpenStreetMapImageryProvider({url:'https://tile.openstreetmap.org/'})
    const base=v.imageryLayers.addImageryProvider(imagery);base.brightness=.65;base.saturation=.65
    for(const name of ['risk','wind','buildings','routes','active']) {
      const source=new CustomDataSource(name);this.sources[name]=source;this.layers.add(name,source)
      void v.dataSources.add(source)
    }
    v.screenSpaceEventHandler.setInputAction((event:{position:Cartesian2})=>{
      const picked=v.scene.drillPick(event.position).find(item=>typeof item?.id?.properties?.segmentIndex?.getValue(v.clock.currentTime)==='number')
      const index=picked?.id?.properties?.segmentIndex?.getValue(v.clock.currentTime)
      if(typeof index==='number')this.callbacks.onSegment(index)
    },ScreenSpaceEventType.LEFT_CLICK)
    this.removeTick=v.clock.onTick.addEventListener(()=>{
      const now=performance.now()
      if(now-this.lastTick<200)return
      this.lastTick=now
      this.callbacks.onProgress(Math.max(0,Math.min(1,JulianDate.secondsDifference(v.clock.currentTime,this.start)/this.duration)))
    })
    v.scene.renderError.addEventListener((_scene:unknown,error:Error)=>this.callbacks.onError(error.message))
  }
  setField(field:RiskField|null,altitude:number,layer:RiskLayer) {
    if(!field?.cells.length){for(const name of ['risk','wind','buildings'])this.sources[name].entities.removeAll();this.field=null;return}
    const changed=this.field!==field||this.altitude!==altitude
    this.field=field;this.altitude=altitude
    const risk=this.sources.risk.entities;risk.removeAll()
    const dlat=field.cell_size_m/111320/2,dlon=dlat/Math.cos(field.cells[0].latitude*Math.PI/180)
    risk.add({name:'Weather field',rectangle:{coordinates:Rectangle.fromDegrees(
      Math.min(...field.cells.map(c=>c.longitude))-dlon,Math.min(...field.cells.map(c=>c.latitude))-dlat,
      Math.max(...field.cells.map(c=>c.longitude))+dlon,Math.max(...field.cells.map(c=>c.latitude))+dlat),
      height:altitude-15,material:new ImageMaterialProperty({image:texture(field,layer),transparent:true})}})
    if(changed) {
      this.fieldBuilds++
      const wind=this.sources.wind.entities,buildings=this.sources.buildings.entities
      wind.removeAll();buildings.removeAll()
      wind.suspendEvents();buildings.suspendEvents()
      for(const cell of field.cells) {
        if(cell.row%3===1&&cell.col%3===1) {
          const end=windDestination(cell.latitude,cell.longitude,cell.wind_direction,100+cell.wind_speed*22)
          wind.add({polyline:{positions:Cartesian3.fromDegreesArrayHeights([cell.longitude,cell.latitude,altitude+35,end.longitude,end.latitude,altitude+35]),
            width:5,material:new PolylineArrowMaterialProperty(Color.fromCssColorString('#b8e7ef').withAlpha(.75))}})
        }
        if(cell.row%4===0&&cell.col%4===0&&cell.row>1&&cell.col>1) {
          const h=24+(cell.row*17+cell.col*11)%74
          buildings.add({name:'Schematic building',position:Cartesian3.fromDegrees(cell.longitude,cell.latitude,h/2),
            box:{dimensions:new Cartesian3(100,80,h),material:Color.fromCssColorString('#2b5366').withAlpha(.8),
              outline:true,outlineColor:Color.fromCssColorString('#75a3af').withAlpha(.4)}})
        }
      }
      wind.resumeEvents();buildings.resumeEvents()
    }
    this.viewer.scene.requestRender()
  }
  setRoutes(mission:MissionResult|null,selected:RouteSelection,replanned:RouteData|null) {
    if(this.mission!==mission) {
      this.mission=mission;this.routeBuilds++
      this.sources.routes.entities.removeAll();this.routeEntities.clear()
      if(mission)for(const [method,route] of Object.entries(mission.routes)) {
        if(!route?.coordinates.length)continue
        const key=method as RouteMethod
        this.routeEntities.set(key,this.sources.routes.entities.add({name:method,polyline:{
          positions:Cartesian3.fromDegreesArrayHeights(route.coordinates.flatMap(p=>[p.longitude,p.latitude,p.altitude_m+10])),
          width:3,material:new PolylineDashMaterialProperty({color:Color.fromCssColorString(route.feasible?colors[key]:'#ee806f'),dashLength:method==='direct'?12:64})}}))
      }
    }
    this.routeEntities.forEach((entity,key)=>{if(entity.polyline)entity.polyline.width=new ConstantProperty(key===selected?6:2)})
    const route=activeRoute(mission,replanned,selected)
    if((route?.route_id??'')!==this.routeId) {
      this.routeId=route?.route_id??'';this.route=route
      this.sources.active.entities.removeAll();this.uav=undefined
      if(route?.feasible&&route.coordinates.length)this.buildActive(route,selected==='replanned')
    }
    this.viewer.scene.requestRender()
  }
  private buildActive(route:RouteData,replanned:boolean) {
    const entities=this.sources.active.entities,points=route.coordinates
    const fractions=routeFractions(points),duration=Math.max(route.duration_s,30)
    this.duration=duration;this.start=JulianDate.now()
    const end=JulianDate.addSeconds(this.start,duration,new JulianDate())
    const positions=points.map(p=>Cartesian3.fromDegrees(p.longitude,p.latitude,p.altitude_m+26))
    if(points.length>1) {
      entities.add({polyline:{positions,width:6,material:Color.fromCssColorString(replanned||route.method==='budget'?'#ffc36b':'#6ed8f2')}})
      for(let i=0;i<positions.length-1;i++)entities.add({properties:{segmentIndex:i},polyline:{
        positions:[positions[i],positions[i+1]],width:18,material:Color.WHITE.withAlpha(.018)}})
    }
    for(const [point,label,color] of [[points[0],'起点','#42d4ac'],[points.at(-1)!,'终点','#f8b767']] as const) {
      entities.add({position:Cartesian3.fromDegrees(point.longitude,point.latitude,point.altitude_m+20),
        point:{pixelSize:13,color:Color.fromCssColorString(color),outlineColor:Color.WHITE,outlineWidth:2},
        label:{text:label,font:'15px sans-serif',style:LabelStyle.FILL,fillColor:Color.WHITE,
          pixelOffset:new Cartesian2(0,-25),scaleByDistance:new NearFarScalar(300,1,20000,.65)}})
    }
    let position:SampledPositionProperty|Cartesian3=positions[0]
    if(points.length>1&&fractions.at(-1)!>0) {
      const samples=new SampledPositionProperty()
      points.forEach((_p,i)=>samples.addSample(JulianDate.addSeconds(this.start,fractions[i]*duration,new JulianDate()),positions[i]))
      position=samples
    }
    this.uav=entities.add({name:'UAV',position,
      availability:new TimeIntervalCollection([new TimeInterval({start:this.start,stop:end})]),
      ...(position instanceof SampledPositionProperty?{orientation:new VelocityOrientationProperty(position)}:{}),
      model:{uri:'/models/aeroweather_uav.gltf',minimumPixelSize:44,maximumScale:30},
      point:{pixelSize:10,color:Color.WHITE,outlineColor:Color.fromCssColorString('#59d0e8'),outlineWidth:3}})
    const clock=this.viewer.clock
    clock.startTime=this.start.clone();clock.stopTime=end;clock.currentTime=this.start.clone();clock.clockRange=ClockRange.CLAMPED
    this.callbacks.onProgress(0)
    if(this.cameraMode==='follow')this.viewer.trackedEntity=this.uav
  }
  setVisibility(showRisk:boolean,showWind:boolean,showBuildings:boolean,routes:Record<RouteMethod,boolean>,selected:RouteSelection) {
    this.layers.setVisible('risk',showRisk);this.layers.setVisible('wind',showWind);this.layers.setVisible('buildings',showBuildings)
    this.routeEntities.forEach((entity,key)=>{entity.show=routes[key]})
    this.sources.active.show=selected==='replanned'||routes[selected]
    this.viewer.scene.requestRender()
  }
  setCamera(mode:CameraMode) {
    this.cameraMode=mode
    this.viewer.trackedEntity=mode==='follow'?this.uav:undefined
    if(mode==='overview'&&this.route?.coordinates.length) {
      const sphere=BoundingSphere.fromPoints(this.route.coordinates.map(p=>Cartesian3.fromDegrees(p.longitude,p.latitude,p.altitude_m)))
      this.viewer.camera.flyToBoundingSphere(sphere,{duration:.7,offset:new HeadingPitchRange(0,-Math.PI/2,Math.max(1500,sphere.radius*3.1))})
    }
    this.viewer.scene.requestRender()
  }
  setPlayback(playing:boolean,speed:number) {
    this.viewer.clock.shouldAnimate=playing&&!!this.uav
    this.viewer.clock.multiplier=speed
    this.viewer.scene.requestRender()
  }
  seek(fraction:number) {
    this.viewer.clock.currentTime=JulianDate.addSeconds(this.start,Math.min(1,Math.max(0,fraction))*this.duration,new JulianDate())
    this.callbacks.onProgress(fraction);this.viewer.scene.requestRender()
  }
  highlight(index:number|null) {
    const entity=this.sources.active.entities.getById('selected-segment')
    if(entity)this.sources.active.entities.remove(entity)
    const a=index===null?null:this.route?.coordinates[index],b=index===null?null:this.route?.coordinates[index+1]
    if(a&&b)this.sources.active.entities.add({id:'selected-segment',polyline:{
      positions:Cartesian3.fromDegreesArrayHeights([a.longitude,a.latitude,a.altitude_m+30,b.longitude,b.latitude,b.altitude_m+30]),
      width:10,material:Color.fromCssColorString('#ffd38b')}})
    this.viewer.scene.requestRender()
  }
  destroy(){this.removeTick();if(!this.viewer.isDestroyed())this.viewer.destroy()}
}
