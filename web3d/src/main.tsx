import React from 'react'
import ReactDOM from 'react-dom/client'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import './styles.css'
import App from './App'

;(window as Window & { CESIUM_BASE_URL?: string }).CESIUM_BASE_URL = '/cesiumStatic/'

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
