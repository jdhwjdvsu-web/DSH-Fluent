/** Existing Web Host services without a public native UI/control surface. */
export const name='simulation-standard-bootstrap';
export function apply(ctx,config){
  ctx.provide('webStartup',{openBrowser:false,host:'127.0.0.1',port:0,trustedHosts:[]});
  ctx.provide('webApp',{getAdvertisedUrl:()=>config.platformUrl});
  ctx.inject(['connection'],scope=>scope.on('connection/request',async(_request,response)=>{
    response.writeHead(403,{'content-type':'application/json'});
    response.end(JSON.stringify({code:'NATIVE_HOST_PIPE_ONLY'}));
  }));
}
