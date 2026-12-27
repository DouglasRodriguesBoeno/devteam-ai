import type { Role } from './state'

const ink = '#303042', wood = '#93543f', trim = '#bc7850', light = '#ffca80', leaf = '#255357'
const rect = (x:number,y:number,w:number,h:number,fill:string) => <rect x={x} y={y} width={w} height={h} fill={fill}/>
const path = (d:string,fill:string) => <path d={d} fill={fill}/>
const repeat = (n:number, fn:(i:number)=>React.ReactNode) => Array.from({length:n},(_,i)=><g key={i}>{fn(i)}</g>)

function Plant({x,y,s=1}:{x:number;y:number;s?:number}) {
  return <g transform={`translate(${x} ${y}) scale(${s})`}>
    {rect(-8,-2,17,3,'#8f574861')}
    {path('M-7 -12H7V-7H6V-2H5V0H-5V-2H-6V-7H-7Z',wood)}
    {rect(-5,-9,10,6,'#e47f51')}{rect(-4,-8,3,6,'#ffac64')}
    {rect(-6,-11,12,3,'#ffd08a')}
    {rect(-1,-25,2,14,leaf)}
    {repeat(5,i=><g transform={`translate(0 ${-12-i*2}) scale(${i%2?1:-1} 1)`}>
      {path('M0 0V-5H2V-8H5V-10H11V-4H9V-2H6V0Z',leaf)}
      {path('M1 -2V-5H3V-7H5V-9H10V-6H8V-4H6V-2Z',i%3?'#53a558':'#7dbc54')}
      {rect(5,-8,4,2,'#c0dc60')}
    </g>)}
  </g>
}
function Window({x}:{x:number}) {
  return <g transform={`translate(${x} 24)`}>
    {rect(0,0,56,49,wood)}{rect(1,1,54,47,light)}{rect(3,3,50,42,'#8edbfa')}
    {rect(3,17,50,23,'#b1edff')}{rect(3,25,50,14,'#dcfaff')}
    {path('M4 15H8V12H14V9H21V12H24V15H28V17H4ZM32 21H36V18H42V15H49V19H52V23H32Z','#fffef3')}
    {repeat(9,i=><g transform={`translate(${3+i*5} ${24+(i*7)%12})`}>
      {rect(0,0,7,10,'#79bfc7')}{rect(2,2,2,3,'#d3f5e8')}
    </g>)}
    {repeat(7,i=><g transform={`translate(${3+i*7} 45)`}>
      {rect(0,-9,8,9,'#54a481')}{rect(1,-12-i%3*2,6,10,'#91ce76')}{rect(1,-12-i%3*2,4,3,'#d1ea82')}
    </g>)}
    {rect(26,2,4,44,trim)}{rect(26,2,2,44,'#fff1c7')}
    {rect(2,22,52,3,trim)}{rect(2,22,52,2,'#fff6d7')}
    {rect(-2,45,60,5,wood)}{rect(-1,45,58,3,'#ffe1a2')}
    {repeat(2,i=><g transform={i?'translate(56 0) scale(-1 1)':''}>
      {path('M-2 1H10V10H8V18H6V23H4V31H6V45H-2Z','#447574')}
      {path('M0 1H8V10H6V17H4V22H1V30H4V43H0Z','#7bc4a8')}
      {rect(-2,24,7,3,'#ffb452')}
    </g>)}
    {rect(-4,-2,64,3,wood)}{rect(-3,-2,62,1,light)}
  </g>
}
function Lamp({x}:{x:number}){
  return <g transform={`translate(${x} 9)`}>
    {rect(-1,0,2,13,ink)}
    {path('M-3 12H3V15H5V17H7V20H-7V17H-5V15H-3Z',leaf)}
    {rect(-6,19,12,2,'#f49740')}{rect(-3,20,6,3,'#fff9ab')}
    {path('M-5 21H5L16 52H-16Z','#fff7ac44')}
  </g>
}
function Shelf(){
  return <g transform="translate(24 51)">
    {rect(0,0,34,51,wood)}{rect(2,2,30,47,trim)}
    {repeat(3,j=><g transform={`translate(3 ${3+j*15})`}>
      {rect(0,0,28,13,'#693f37')}
      {repeat(6,i=>{
        const h=7+(i+j*2)%5
        return <g transform={`translate(${1+i*4} ${13-h})`}>
          {rect(0,0,3,h,['#69b69e','#eea250','#fa7455','#4e818c','#ffe6ac'][(i+j)%5])}
          {rect(0,2,3,1,'#ffe8b3')}
        </g>})}
      {rect(-1,13,30,1,light)}
    </g>)}
    {rect(-1,-1,36,3,wood)}{rect(0,-1,34,1,light)}
    <Plant x={11} y={-1} s={.69}/>
    {rect(20,-7,9,6,'#287478')}{rect(19,-9,11,3,'#6dc5ac')}
  </g>
}
function Board(){
  return <g transform="translate(260 38)">
    {rect(0,0,34,31,wood)}{rect(2,2,30,27,'#d9925c')}
    {repeat(5,i=><g transform={`translate(${4+(i%3)*9} ${5+Math.floor(i/3)*11+i%2*2})`}>
      {rect(0,1,7,8,trim)}{rect(0,0,7,8,['#ffeb97','#abe2ca','#fff3d1','#fda59d','#ffeb97'][i])}
      {rect(3,0,1,1,ink)}{rect(1,3,5,1,'#75423555')}{rect(1,5,3,1,'#75423555')}
    </g>)}
  </g>
}
export function Room(){
  return <svg className="room" viewBox="0 0 320 246" shapeRendering="crispEdges" aria-hidden>
    <defs>
      <pattern id="floor" width="78" height="20" patternUnits="userSpaceOnUse">
        {rect(0,0,78,20,'#d8925d')}
        {rect(0,1,78,9,'#f7bf7e')}{rect(0,11,78,9,'#f9c88b')}
        {repeat(2,i=><g transform={`translate(0 ${i*10})`}>
          {rect(0,1,78,1,'#ffe29e')}{rect(14+i*38,0,1,10,'#d8925d')}
          {rect(21+i*18,4,15,1,'#ffe09d')}{rect(4+i*33,7,6,1,'#eeb06e')}{rect(62-i*34,6,10,1,'#eeb06e')}
        </g>)}
      </pattern>
    </defs>
    {path('M19 6H301V96L318 224V234H314V237H6V234H2V224L19 96Z','#6d4239')}
    {path('M20 94H300L316 224V232H4V224Z',trim)}
    {path('M21 92H299L315 225H5Z','url(#floor)')}
    {rect(5,225,310,2,'#ffda8d')}{rect(5,227,310,2,wood)}
    {rect(21,8,278,88,'#ffe6b7')}
    {repeat(35,i=>rect(21+i*8,12,1,66,'#f8d9a9'))}
    {rect(21,76,278,20,'#4b7770')}
    {repeat(35,i=>rect(21+i*8,78,1,17,'#375959'))}
    {rect(21,75,278,4,wood)}{rect(21,75,278,2,light)}
    {rect(21,92,278,5,wood)}{rect(21,92,278,2,light)}
    {rect(20,7,280,6,trim)}{rect(20,7,280,2,light)}{rect(21,13,278,3,'#683c3122')}
    {repeat(2,i=><g transform={i?'translate(320 0) scale(-1 1)':''}>
      {rect(20,8,4,88,wood)}{rect(21,8,2,87,light)}
      {path('M23 97L8 224H12L27 97Z','#80403233')}
      {path('M62 97H117L91 136H36Z','#fff9c347')}
    </g>)}
    <Window x={62}/><Window x={202}/>
    <Lamp x={128}/><Lamp x={192}/>
    {rect(136,29,48,23,wood)}{rect(137,30,46,20,light)}{rect(139,32,42,16,'#204852')}
    <text x="160" y="43.7" fill="#ffda87" fontFamily="monospace" textAnchor="middle" fontWeight="bold" fontSize="10">Study!</text>
    <Shelf/><Board/>
    <Plant x={280} y={107} s={1.14}/><Plant x={24} y={207} s={1.25}/><Plant x={295} y={206} s={1.1}/>
    <Plant x={105} y={102} s={.75}/><Plant x={215} y={102} s={.78}/>
    {rect(155,193,10,6,'#dc9861')}{rect(151,191,18,5,'#f0a470')}
    <Plant x={160} y={195} s={.7}/>
  </svg>
}

export const palette = {
  orchestrator:['#3268c7','#71bbff','#433147','#f4a970','#ffcc91'],
  developer:['#16876d','#6cdeb0','#392c35','#b55d3b','#e99964'],
  qa:['#8651bd','#ca9cfa','#683953','#ea916c','#ffc397']
}
export function Avatar({role}:{role:Role}){
  const [shirt,accent,hair,shade,skin]=palette[role]
  return <svg viewBox="0 0 32 34" aria-hidden shapeRendering="crispEdges">
    {role==='qa' && <>{rect(4,8,24,21,ink)}{rect(5,9,22,19,hair)}{rect(6,10,2,16,'#aa5c6d')}</>}
    {path('M10 22H22V24H25V27H27V34H5V27H7V24H10Z',ink)}
    {path('M10 24H22V26H24V28H25V34H7V28H8V26H10Z',shirt)}
    {rect(12,24,8,3,accent)}{rect(15,27,2,7,accent)}{rect(9,28,2,6,accent)}
    {path('M9 3H23V5H26V8H28V18H26V21H23V23H20V25H12V23H9V21H6V18H4V8H6V5H9Z',ink)}
    {path('M8 10H24V14H26V17H24V20H21V22H11V20H8V17H6V14H8Z',shade)}
    {path('M9 10H23V19H21V21H11V19H9Z',skin)}
    {rect(11,14,2,4,ink)}{rect(19,14,2,4,ink)}{rect(15,19,3,1,'#ae513c')}
    {rect(9,17,2,1,'#e97756')}{rect(21,17,2,1,'#e97756')}
    {path('M9 4H23V6H25V8H26V14H23V11H20V9H17V11H13V12H9V14H6V8H7V6H9Z',hair)}
    {role==='orchestrator' && <>
      {path('M7 8V3H13V1H22V3H25V7Z',ink)}{rect(9,5,14,3,hair)}{rect(14,3,7,3,hair)}
      {rect(9,6,5,2,'#805150')}{rect(15,4,5,2,'#805150')}
      {path('M8 13H24V17H23V19H18V18H17V15H15V18H14V19H9V17H8Z',ink)}
      {rect(10,14,4,3,'#80a9c3')}{rect(18,14,4,3,'#80a9c3')}{rect(11,14,2,3,ink)}{rect(19,14,2,3,ink)}
    </>}
    {role==='developer' && <>
      {rect(8,4,16,5,hair)}{rect(10,3,12,3,hair)}{rect(12,8,8,4,hair)}
      {path('M4 14V7H6V4H9V2H23V4H26V7H28V14H26V8H24V5H21V4H11V5H8V8H6V14Z',ink)}
      {repeat(2,i=><g transform={`translate(${i?24:2} 12)`}>{rect(0,0,6,8,ink)}{rect(1,1,4,6,shirt)}{rect(2,1,2,4,accent)}</g>)}
    </>}
    {role==='qa' && <>
      {rect(10,2,12,5,ink)}{rect(10,4,12,5,hair)}{rect(8,8,4,6,hair)}
      {rect(10,6,6,2,'#ac6572')}{rect(8,8,3,2,'#ac6572')}
      {rect(21,7,6,2,accent)}{rect(23,5,2,6,accent)}{rect(23,7,2,2,'#fff3a4')}
    </>}
  </svg>
}

// The desk and the character are separate layers so activity can move the sprite.
export function Desk({role}:{role:Role}){
  const [deep,soft]=palette[role]
  return <svg viewBox="0 0 82 54" aria-hidden shapeRendering="crispEdges">
    {rect(5,34,72,18,'#94553655')}
    {rect(6,31,70,18,deep)}{rect(8,33,66,14,soft)}{rect(10,35,62,10,deep)}
    {rect(11,28,5,15,wood)}{rect(67,28,5,15,wood)}
    {rect(12,31,2,10,trim)}{rect(68,31,2,10,trim)}
    {rect(6,15,70,15,wood)}{rect(7,16,68,11,light)}
    {rect(7,26,68,2,trim)}{rect(8,27,66,1,'#ffe4a1')}
    {rect(12,18,24,3,'#c28052')}{rect(18,14,10,6,ink)}
    {rect(10,1,26,17,ink)}{rect(11,2,24,13,'#1c4152')}
    {rect(13,4,3,1,'#ff9173')}{rect(17,4,3,1,soft)}
    {repeat(4,i=>rect(14+i%2*3,7+2*i,[13,10,14,6][i],1,i%2?'#f3efc4':soft))}
    {rect(36,20,16,5,ink)}{rect(37,20,14,4,'#eee6cc')}
    {repeat(5,i=>rect(38+i*3,21,1,2,'#918485'))}
    {rect(54,21,3,3,ink)}
    {rect(61,16,8,5,wood)}{rect(62,17,6,3,light)}
    {rect(59,15,7,8,deep)}{rect(59,15,7,6,soft)}{rect(60,15,5,2,wood)}
  </svg>
}
