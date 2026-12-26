// The share page's viewer. It loads this share's mesh.glb and about.json by paths relative to the
// page.
import * as THREE from "three";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
const el=document.getElementById("v");
const r=new THREE.WebGLRenderer({antialias:true});r.setSize(innerWidth,innerHeight);el.appendChild(r.domElement);
const s=new THREE.Scene();s.background=new THREE.Color(0x14161a);
const c=new THREE.PerspectiveCamera(50,innerWidth/innerHeight,0.01,1000);
s.add(new THREE.HemisphereLight(0xffffff,0x444444,2.2));
const d=new THREE.DirectionalLight(0xffffff,2);d.position.set(2,4,3);s.add(d);
const o=new OrbitControls(c,r.domElement);
new GLTFLoader().load("mesh.glb",g=>{s.add(g.scene);
const b=new THREE.Box3().setFromObject(g.scene),ctr=b.getCenter(new THREE.Vector3()),
sz=b.getSize(new THREE.Vector3()).length()||1;
o.target.copy(ctr);c.position.copy(ctr).add(new THREE.Vector3(sz,sz*0.8,sz));o.update();});
fetch("about.json").then(x=>x.json()).then(a=>{
const box=document.getElementById("a");box.textContent="";
const lines=a.lines??[a.scale?.statement,...(a.limits??[])].filter(Boolean);
for(const l of lines){const p=document.createElement("p");p.textContent=l;box.appendChild(p);}});
addEventListener("resize",()=>{c.aspect=innerWidth/innerHeight;c.updateProjectionMatrix();
r.setSize(innerWidth,innerHeight);});
r.setAnimationLoop(()=>r.render(s,c));
