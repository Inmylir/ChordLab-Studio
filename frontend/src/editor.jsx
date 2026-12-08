import React, {useState} from 'react';
import {Redo2, RotateCcw, Undo2} from 'lucide-react';
import {api} from './api';

const empty = {items: [], version: 0, past: [], future: [], dirty: false};

export function useEditor(path, kind, notify) {
  const [state, setState] = useState(empty);
  const ordered = items => [...items].sort((a,b) => a.start - b.start);
  return {
    ...state,
    load: result => setState({...empty, ...result}),
    change: items => setState(s => ({...s, items, past: [...s.past.slice(-34), s.items], future: [], dirty: true})),
    undo: () => setState(s => s.past.length ? {...s, items: s.past.at(-1), past: s.past.slice(0,-1),
                                               future: [s.items,...s.future], dirty:true} : s),
    redo: () => setState(s => s.future.length ? {...s, items:s.future[0], past:[...s.past,s.items],
                                                 future:s.future.slice(1), dirty:true} : s),
    save: async (restore = false) => {
      try {
        const items = restore ? null : ordered(state.items).map(n => kind === 'chords' ?
          {start:n.start,end:n.end,chord:n.chord} : {start:n.start,end:n.end,pitch:n.pitch,velocity:n.velocity,
            track:n.track,confidence:n.confidence,pitch_bends:n.pitch_bends});
        const saved = await api(path + '/' + kind, 'PATCH', {version:state.version,items});
        setState(s => ({...(restore ? empty : s), ...saved, dirty:false}));
        return true;
      } catch (error) {notify(error); return false;}
    },
  };
}

export function Toolbar({editor, clear, t}) {
  return <div className="editor-actions">
    <button className="icon-button" title={t('撤销','Undo')} disabled={!editor.past.length} onClick={editor.undo}><Undo2 size={15}/></button>
    <button className="icon-button" title={t('重做','Redo')} disabled={!editor.future.length} onClick={editor.redo}><Redo2 size={15}/></button>
    <button className="icon-button" title={t('恢复识别结果','Restore analysis result')} onClick={async () => {if (await editor.save(true)) clear();}}><RotateCcw size={15}/></button>
    <button className="secondary small" disabled={!editor.dirty} onClick={async () => {if (await editor.save()) clear();}}>{t('保存','Save')}</button>
  </div>;
}
