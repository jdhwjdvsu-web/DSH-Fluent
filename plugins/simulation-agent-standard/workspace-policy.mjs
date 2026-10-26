import {resolve,relative,isAbsolute,join,dirname} from 'node:path';
import {existsSync,lstatSync,readdirSync} from 'node:fs';
export function checkedPath(root,value='.'){
 if(typeof value!=='string'||value.includes(':')&&!/^[A-Za-z]:[\\/]/.test(value)||value.startsWith('\\\\'))throw Error('NATIVE_WORKSPACE_PATH_REJECTED');
 const path=resolve(root,value),rel=relative(root,path);
 if(rel.startsWith('..')||isAbsolute(rel))throw Error('NATIVE_WORKSPACE_PATH_REJECTED');
 for(let p=path;;p=dirname(p)){
  if(existsSync(p)){const stat=lstatSync(p);if(stat.isSymbolicLink()||stat.isFile()&&stat.nlink>1)throw Error('NATIVE_REPARSE_OR_HARDLINK_REJECTED');}
  if(p===resolve(root))break;
 }
 return path;
}
function checkTree(root,directory){
 for(const entry of readdirSync(directory,{withFileTypes:true})){
  const path=checkedPath(root,join(directory,entry.name));
  if(entry.isDirectory())checkTree(root,path);
 }
}
export function workspaceGuard(root,name,args={}){
 try{
  if(args.sandbox_permissions==='danger-full-access')return 'UNCONFINED_ESCALATION_DISABLED';
  if(['web_fetch','web_search','present','subagent','subagent_fork','send_message','interrupt_agent','schedule_create','schedule_update','schedule_delete','skill','workflow'].includes(name))return 'NATIVE_EXTRA_CAPABILITY_NOT_QUALIFIED';
  if(name==='working_directory'&&args.cd&&resolve(root,args.cd)!==resolve(root))return 'NATIVE_CWD_FIXED_TO_ISOLATED_CHECKOUT';
  if(name==='glob'&&typeof args.pattern==='string'&&(/(^|[\\/])\.\.([\\/]|$)/.test(args.pattern)||isAbsolute(args.pattern)||args.pattern.includes(':')))return 'NATIVE_GLOB_PATTERN_OUTSIDE_CHECKOUT';
  if(['read','write','edit','read_image'].includes(name))checkedPath(root,args.file_path);
  if(['glob','grep'].includes(name)){const p=checkedPath(root,args.path||'.');if(lstatSync(p).isDirectory())checkTree(root,p);}
 }catch(error){return error.message;}
}
