import {createPortal} from 'react-dom';
import React,{useEffect,useState} from 'react';
import {Menu,X} from 'lucide-react';
const MAIN=['AI Assistant','Dashboard','Products & Inventory','Demand Forecasting','Orders & Logistics','Supplier Analytics','Reports','Settings'];
export default function NavDrawer<T extends string>({items,active,onSelect}:{items:T[];active:string;onSelect:(m:T)=>void}){
  const [open,setOpen]=useState(false);
  useEffect(()=>{const f=(e:KeyboardEvent)=>{if(e.key==='Escape')setOpen(false)};window.addEventListener('keydown',f);return()=>window.removeEventListener('keydown',f)},[]);
  return <>
    <button className="iconbtn burger" onClick={()=>setOpen(!open)} aria-label="Menu" aria-expanded={open}><Menu size={18}/></button>
    {createPortal(<>
    <div className={open?'scrim open':'scrim'} onClick={()=>setOpen(false)}/>
    <aside className={open?'drawer open':'drawer'}>
      <button className="iconbtn" onClick={()=>setOpen(false)} aria-label="Close menu"><X size={18}/></button>
      <nav aria-label="Sidebar navigation">{[...MAIN.filter(m=>(items as string[]).includes(m)) as T[],...items.filter(m=>!MAIN.includes(m))].map(m=><button key={m} className={active===m?'drawerlink active':'drawerlink'} onClick={()=>{setOpen(false);onSelect(m)}}><span>{m}</span></button>)}</nav>
    </aside>
    </>,document.body)}
  </>;
}
