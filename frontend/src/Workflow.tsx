type CardSummary={state:string;listing:{player:string;set_name:string;reviewed:boolean};issues:string[];front_url?:string|null;back?:string|null;back_url?:string|null};
export function cardStatus(card:CardSummary){
  if(['queued','processing'].includes(card.state))return 'Processing';
  if(card.state==='exported')return 'CSV exported';
  if(card.state==='failed')return 'Processing failed';
  if(!card.listing.player||!card.listing.set_name)return 'Needs identification';
  if(!card.listing.reviewed)return 'To review';
  if(card.issues.some(issue=>issue!=='Upload all photos'))return 'Fix listing';
  if(!card.front_url||(card.back&&!card.back_url))return 'Reviewed · upload photos';
  return 'Ready to export';
}
type Props={storageMessage?:string;onStorage?:()=>void;total:number;newCount:number;reviewCount:number;uploadCount:number;readyCount:number;fixCount:number;exportedCount:number;disabled:boolean;identificationReady:boolean;uploadReady:boolean;onImport:()=>void;onIdentify:()=>void;onReview:()=>void;onFix:()=>void;onUpload:()=>void;onExport:()=>void};
export function Workflow(p:Props){
  const next=p.total===0?'Add photos from your source folder to begin.':p.newCount?`Identify ${p.newCount} new cards, then check their details.`:p.reviewCount?`Review ${p.reviewCount} remaining cards. Use Mark reviewed & next when each looks correct.`:p.fixCount?`Fix ${p.fixCount} listing checks before export. Your completed reviews are saved.`:p.uploadCount?`Reviews are done. Upload photos for ${p.uploadCount} cards, then export.`:p.readyCount?`${p.readyCount} cards are ready. Export the CSV, then finish pricing and publish in eBay.`:p.exportedCount===p.total?'CSV export is complete. Finish your drafts in eBay, or add another batch.':'Some cards are still processing or need attention. Check their status below.';
  return <section className="workflow" aria-label="Listing workflow"><div className="workflow-steps">
    <button disabled={p.disabled} onClick={p.onImport}><b>1 · Add photos</b><small>{p.total} in inventory</small></button>
    <button disabled={p.disabled||!p.newCount||!p.identificationReady} onClick={p.onIdentify}><b>2 · Identify</b><small>{p.newCount?`${p.newCount} new · uses API credits`:'No new cards'}</small></button>
    <button className={p.reviewCount?'next-step':''} disabled={p.disabled||(!p.reviewCount&&!p.fixCount)} onClick={p.reviewCount?p.onReview:p.onFix}><b>3 · Review</b><small>{p.reviewCount?`${p.reviewCount} to review`:p.fixCount?`${p.fixCount} checks to fix`:'Reviews complete'}</small></button>
    <button className={!p.reviewCount&&p.uploadCount?'next-step':''} disabled={p.disabled||!p.uploadCount||!p.uploadReady} onClick={p.onUpload}><b>4 · Upload photos</b><small>{p.uploadCount?`${p.uploadCount} reviewed cards`:'No uploads waiting'}</small></button>
    <button disabled={p.disabled} onClick={p.onStorage}><b>5 · Storage & SKUs</b><small>{p.storageMessage?'Storage setup needed':'Check available storage'}</small></button>
    <button className={p.readyCount?'next-step':''} disabled={p.disabled||!p.readyCount} onClick={p.onExport}><b>6 · Export CSV</b><small>{p.readyCount?`${p.readyCount} ready`:p.exportedCount?`${p.exportedCount} exported`:'Finish the steps first'}</small></button>
  </div><p>{next}{p.fixCount>0&&<button disabled={p.disabled} onClick={p.onFix}>Show checks to fix ({p.fixCount})</button>}</p>{p.readyCount>0&&<small>Exports all ready cards and moves originals to Listed. For a smaller batch, use checkboxes and Export selected CSV.</small>}{p.newCount>0&&!p.identificationReady&&<small>Add your AI connection in Add photos & tools → Settings & connections.</small>}{p.uploadCount>0&&!p.uploadReady&&<small>Add Cloudinary in Add photos & tools → Settings & connections to upload listing photos.</small>}</section>;
}
