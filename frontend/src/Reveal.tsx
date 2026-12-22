import React,{useEffect,useRef} from 'react';
const show=(e?:Element|null)=>e?.classList.add('on');
export default function Reveal({text}:{text:string}){
  const ref=useRef<HTMLSpanElement>(null);
  useEffect(()=>{
    const root=ref.current!;const words=Array.from(root.querySelectorAll('.rw'));
    if(!('IntersectionObserver' in window)){words.forEach(show);return}
    const io=new IntersectionObserver(es=>es.filter(e=>e.isIntersecting).forEach((e,i)=>{(e.target as HTMLElement).style.transitionDelay=`${i*45}ms`;show(e.target);io.unobserve(e.target)}),{rootMargin:'0px 0px -22% 0px'});
    words.forEach(w=>io.observe(w));
    const atEnd=()=>{if(window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-4)words.forEach(show)};
    const move=(e:PointerEvent)=>{const i=words.indexOf(e.target as Element);if(i>=0)words.slice(Math.max(0,i-2),i+4).forEach(show)};
    const tap=(e:PointerEvent)=>{if(e.pointerType!=='mouse')words.forEach(show)};
    window.addEventListener('scroll',atEnd,{passive:true});root.addEventListener('pointermove',move);root.addEventListener('pointerdown',tap);
    return()=>{io.disconnect();window.removeEventListener('scroll',atEnd);root.removeEventListener('pointermove',move);root.removeEventListener('pointerdown',tap)};
  },[text]);
  return <span ref={ref}>{text.split(' ').map((w,i)=><React.Fragment key={text+i}><span className="rw">{w}</span>{' '}</React.Fragment>)}</span>;
}
