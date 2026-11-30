import {Component,type ErrorInfo,type ReactNode} from 'react'
export class SceneBoundary extends Component<{children:ReactNode},{error:boolean}> {
  state={error:false}
  static getDerivedStateFromError(){return {error:true}}
  componentDidCatch(error:Error,info:ErrorInfo){console.error('Scene rendering failed',error.message,info.componentStack)}
  render(){return this.state.error?<div className="scene-fallback"><h3>三维视图加载失败</h3><p>任务配置与方案比较仍可使用。</p><button className="quiet-button" onClick={()=>location.reload()}>重新加载页面</button></div>:this.props.children}
}
