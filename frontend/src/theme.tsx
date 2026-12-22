import React,{useEffect,useState} from 'react';
import {Moon,Sun} from 'lucide-react';
const KEY='logfob-theme';
const read=()=>{try{return localStorage.getItem(KEY)}catch{return null}};
const system=()=>window.matchMedia('(prefers-color-scheme: dark)');
const apply=(dark:boolean)=>document.documentElement.classList.toggle('dark-theme',dark);
export function initTheme(){const s=read();apply(s?s==='dark':system().matches)}
export function useTheme(){
  const [dark,setDark]=useState(()=>document.documentElement.classList.contains('dark-theme'));
  useEffect(()=>{apply(dark)},[dark]);
  useEffect(()=>{const m=system(),f=()=>{if(!read())setDark(m.matches)};m.addEventListener('change',f);return()=>m.removeEventListener('change',f)},[]);
  const set=(v:boolean)=>{try{localStorage.setItem(KEY,v?'dark':'light')}catch{}setDark(v)};
  return [dark,set] as const;
}
export function LoginThemeToggle(){const [d,set]=useTheme();return <button className="iconbtn login-theme" onClick={()=>set(!d)} aria-label={d?'Switch to light mode':'Switch to dark mode'}>{d?<Sun size={16}/>:<Moon size={16}/>}</button>}
