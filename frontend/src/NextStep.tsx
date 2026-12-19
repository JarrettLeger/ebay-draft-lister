type Props={newCount:number;reviewCount:number;uploadCount:number;readyCount:number;fixCount:number;total:number;disabled:boolean;running:boolean;dirty:boolean;uploadReady:boolean;aiReady:boolean;storageMessage?:string;checking:boolean;onAdd:()=>void;onIdentify:()=>void;onReview:()=>void;onFix:()=>void;onUpload:()=>void;onExport:()=>void;onStorage:()=>void;onSettings:()=>void};
export function NextStep(p:Props){
  let title='Start a new batch',text='Copy all front/back photos to your NAS folder, then sync.',button='Add / sync photos',action=p.onAdd,blocked=false;
  if(p.running){title='Processing your cards';text='Progress is saved as each card finishes. You can browse while it runs.';button='Processing…';blocked=true;}
  else if(p.dirty){title='Save your card edits';text='Save edits or mark this card reviewed before continuing.';button='Save edits below';blocked=true;}
  else if(p.newCount){title='Identify new cards';text=`${p.newCount} cards need identification before review.`;button=p.aiReady?'Identify new cards':'Set up AI connection';action=p.aiReady?p.onIdentify:p.onSettings;}
  else if(p.reviewCount){title='Review your cards';text=`${p.reviewCount} cards left. Check both photos and fields, then use Mark reviewed & next.`;button=`Review remaining (${p.reviewCount})`;action=p.onReview;}
  else if(p.fixCount){title='Resolve listing checks';text=`${p.fixCount} reviewed cards need a correction before export.`;button='Show cards to fix';action=p.onFix;}
  else if(p.uploadCount){title='Reviews complete — upload listing photos';text='This sends your reviewed photos to Cloudinary so eBay can display them. It does not publish listings.';button=p.uploadReady?`Upload reviewed photos (${p.uploadCount})`:'Set up photo hosting';action=p.uploadReady?p.onUpload:p.onSettings;}
  else if(p.readyCount&&p.storageMessage){title='Photos uploaded — choose storage';text=p.storageMessage;button='Resolve storage & SKUs';action=p.onStorage;}
  else if(p.readyCount){title='Photos uploaded — export your drafts';text='Download the CSV, then import it into eBay and finish pricing there. Export also saves inventory SKUs and moves originals to Listed.';button=p.checking?'Checking export…':`Export eBay CSV (${p.readyCount})`;action=p.onExport;blocked=p.checking;}
  else if(p.total){title='Batch exported';text='Your saved batch is in Batch history. Finish the drafts in eBay, or start another batch.';}
  return <section className="next-action-guide" aria-label="Your next step" aria-live="polite"><div><small>YOUR NEXT STEP</small><h2>{title}</h2><p>{text}</p></div><button className="primary" disabled={p.disabled||blocked} onClick={action}>{button}</button></section>;
}
