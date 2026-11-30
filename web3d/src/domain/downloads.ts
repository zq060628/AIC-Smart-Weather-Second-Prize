import type {RouteData,RouteSelection} from '../types'
export function routeGeoJson(route:RouteData,method:RouteSelection) {
  const coordinates=route.coordinates.map(p=>[p.longitude,p.latitude,p.altitude_m])
  return {type:'Feature',properties:{method,route_id:route.route_id,path_hash:route.path_hash,feasible:route.feasible,budget_report:route.budget_report??null},
    geometry:coordinates.length===1?{type:'Point',coordinates:coordinates[0]}:{type:'LineString',coordinates}}
}
export function downloadJson(value:unknown,name:string) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}))
  const link=document.createElement('a');link.href=url;link.download=name;link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
