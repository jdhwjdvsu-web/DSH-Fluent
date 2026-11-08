// URL identifies one window workspace. Authentication and per-task receipts
// remain separate; opening a new window never clears another window's storage.
export function launchIdentity(url:URL){
 let id=url.searchParams.get('launch');
 if(!id||!/^[a-f0-9]{32}$/.test(id)){id=crypto.randomUUID().replaceAll('-','');url.searchParams.set('launch',id)}
 return id;
}
export function workspaceKey(launch:string,name:string){return `dsh-window-${launch}-${name}`}
