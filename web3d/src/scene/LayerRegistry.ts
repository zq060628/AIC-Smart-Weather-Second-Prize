/** Visibility is independent of geometry lifetime. */
export class LayerRegistry<T extends {show:boolean}> {
  private items=new Map<string,T>()
  add(name:string,layer:T){this.items.set(name,layer);return layer}
  setVisible(name:string,visible:boolean){const layer=this.items.get(name);if(layer)layer.show=visible}
  get(name:string){return this.items.get(name)}
}
