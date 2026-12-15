const names='neutral happy laughing funny sad angry crying loving embarrassed surprised shocked thinking winking cool relaxed delicious kissy confident sleepy silly confused'.split(' ');
function draw(name,k,bg=false){
 const p=Buffer.alloc(4096,bg?17:0),ink=5,eye=1;
 const is=(...a)=>a.includes(name);
 let jump=is('happy','laughing','winking','funny'),talk=is('talking','laughing','funny'),sleep=is('sleepy','relaxed'),think=is('thinking','confused'),listen=is('listening');
 let t=k%16,q=t%8;
 let y=jump?[0,-1,-2,-2,-1,0,0,0][q]:sleep?1:t>=5&&t<=11?-1:0;
 let x=is('angry','shocked')?[0,1,0,-1][t%4]:0;
 let pix=(a,b,w,h,c=ink)=>{a=(a+5+x)*2;b=(b+5+y)*2;for(let j=b;j<b+2*h;j++)p.fill(c,64*j+a,64*j+a+2*w)};
 // 22 x 22. One silhouette, a sprout and two feet.
 let squash=jump&&q===7?1:0;
 let sy=6+squash+(sleep?1:0);
 let sway=think||listen?1:t<5?-1:0;
 pix(10,sy-2,2,3);pix(9+sway,sy-2,4,1);
 pix(6+sway,sy-4,4,2);pix(7+sway,sy-2,3,1);
 pix(12+sway,sy-3,3,2);pix(13+sway,sy-4,3,2);
 pix(6,sy,10,1);pix(4,sy+1,14,1);pix(3,sy+2,16,2);pix(2,sy+4,18,17-sy-4);
 pix(3,17,16,1);
 let feet=jump&&y<0;
 pix(5-(feet?1:0),18,4,2);pix(13+(feet?1:0),18,4,2);
 let gaze=think||listen?2:is('neutral')&&t>=3&&t<8?-1:0;
 let blink=t===11;
 for(let i=0;i<2;i++){
 let u=6+8*i+gaze,v=10+squash+(think?-1:0);
 if(is('happy','laughing','delicious')||is('funny')&&i===0||is('winking')&&i===1){pix(u-1,v+1,1,1,eye);pix(u,v,2,1,eye);pix(u+2,v+1,1,1,eye)}
 else if(is('loving')){pix(u-1,v,1,1,eye);pix(u+1,v,1,1,eye);pix(u-1,v+1,3,1,eye);pix(u,v+2,1,1,eye)}
 else if(is('cool')){pix(4,10,14,1,eye);pix(u-1,11,4,2,eye)}
 else if(is('angry','confident')){pix(u+(i?1:-1),v,2,1,eye);pix(u,v+1,2,2,eye)}
 else if(is('silly','confused')&&i){pix(u-1,v,1,1,eye);pix(u+1,v,1,1,eye);pix(u,v+1,1,1,eye);pix(u-1,v+2,1,1,eye);pix(u+1,v+2,1,1,eye)}
 else if(sleep||blink||is('kissy'))pix(u-1,12,3,1,eye);
 else if(is('sad','crying')){pix(u,11,2,2,eye);pix(u+(i?-1:1),10,2,1,eye);if(is('crying'))pix(u,13+Math.floor(q/3),1,2,eye)}
 else pix(u,v,2,is('shocked')?4:3,eye)
 }
 if(talk){let h=[0,1,2,1,0,2,2,1][q];if(h)pix(10,14,2,h,eye)}
 if(is('surprised','shocked','kissy'))pix(10,14,2,2,eye);
 if(is('embarrassed')){pix(4,14,3,1,eye);pix(15,14,3,1,eye)}
 if(is('silly','delicious')){pix(9,14,4,1,eye);pix(11,15,2,1,eye)}
 if(is('sleepy')){let j=Math.floor(t/4);pix(17,4-j,3,1);pix(18,5-j,1,1);pix(17,6-j,3,1)}
 if(is('relaxed')){pix(9,14,1,1,eye);pix(10,15,2,1,eye);pix(12,14,1,1,eye)}
 if(is('thinking'))for(let j=0;j<1+Math.floor(t/6);j++)pix(17+2*j,4-j,1,1);
 if(is('confident')){pix(10,14,3,1,eye);pix(13,13,1,1,eye)}
 if(is('angry')){pix(10,14,2,1,eye);pix(9,15,1,1,eye);pix(12,15,1,1,eye)}
 return p
}
let file='#pragma once\n#include <stdint.h>\nstatic const uint32_t sprites[][32]={\n';
for(const key of names.concat(['listening','talking']))for(let n=0;n<16;n++){
  let src=draw(key,n,false),rows=[];
  for(let y=0;y<32;y++){
    let r=0;
    for(let x=0;x<32;x++)if(src[128*y+x*2]===5)r=(r|(1<<x))>>>0;
    rows.push('0x'+r.toString(16)+'u')
  }
  file+='{'+rows.join(',')+'},\n'
}
require('fs').writeFileSync('device/Sprout/sprites.h',file+'};\n');
