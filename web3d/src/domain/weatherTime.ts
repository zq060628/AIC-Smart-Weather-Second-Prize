import type {WeatherFrame} from '../types'
export function beijingDate(value:string) {return new Date(Date.parse(value)+8*3600000).toISOString().slice(0,10)}
export function beijingHour(value:string) {return new Date(Date.parse(value)+8*3600000).toISOString().slice(11,16)}
export function frameOnDate(frames:WeatherFrame[],date:string,current?:WeatherFrame) {
  const day=frames.filter(frame=>beijingDate(frame.valid_time)===date)
  return day.find(frame=>current&&beijingHour(frame.valid_time)===beijingHour(current.valid_time))??day[0]
}
export function liveFrames(validTime:string,hour:number):WeatherFrame[] {
  const start=Date.parse(validTime)-hour*3600000
  return Array.from({length:48},(_,hour)=>({hour,valid_time:new Date(start+hour*3600000).toISOString()}))
}
