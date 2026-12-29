"""Generate one small, editable layout regression from scratch. No external data."""
from pathlib import Path
import json
import subprocess
import sys
try:
    import pymupdf as pdf
except Exception:
    try:
        import fitz as pdf
    except Exception:
        sys.exit('Demo generator requires PyMuPDF. Use scripts/parse.py directly for existing PDFs.')
if not hasattr(pdf,'open'):
    sys.exit('The installed fitz module is not PyMuPDF. Install PyMuPDF before generating the demo.')


def demo(folder):
    inp=folder/'input'
    inp.mkdir(parents=True,exist_ok=False)
    case=dict(case_id='demo', materials=['sample.pdf'],
              output_contract={'required_fields':['case_id','status','sources','blocks','tables','uncertainty']})
    (inp/'case.json').write_text(json.dumps(case),encoding='utf-8')
    (inp/'task.md').write_text('Restore reading order and detect ambiguity in a merged table.',encoding='utf-8')
    source=pdf.open()
    page=source.new_page(width=420,height=600)
    intended=[]
    for band, y in enumerate([65,200]):
        if band:
            title='Methods across the left and right columns'
            page.insert_text((48,151),title,fontsize=15)
            intended.append(title)
        for col,x in enumerate([34,226]):
            for k in range(3):
                intended.append(f'Band {band+1} column {col+1} line {k+1}')
        # Paint right first. The content-stream order is intentionally misleading.
        for col,x in [(1,226),(0,34)]:
            for k in range(3):
                page.insert_text((x,y+16*k),f'Band {band+1} column {col+1} line {k+1}',fontsize=10)
    page=source.new_page(width=420,height=600)
    for y in (90,120,150,180):
        page.draw_line((60,y),(360,y))
    for x,top in ((60,90),(160,90),(260,120),(360,90)):
        page.draw_line((x,top),(x,180))
    for x,y,word in [(72,110,'Method'),(174,110,'Speed (ms)'),(72,140,'Type'),(174,140,'Mean'),
                     (274,140,'Median'),(72,170,'Model A'),(174,170,'5.7'),(274,170,'4.6'),(275,170,'4.8')]:
        page.insert_text((x,y),word,fontsize=11)
    page=source.new_page(width=420,height=600)
    page.insert_text((34,97),'Table 1. Counter readings',fontsize=11)
    truth=[['Channel','Rate (Hz)','Error (%)'],['North','718.1','0.54'],
           ['West','83.2','2.16'],['Lower','150.3','1.06'],['Standby','0.0','-']]
    for y in (114,136,204):
        page.draw_line((30,y),(375,y),width=.6)
    for i,row in enumerate(truth):
        for j in (2,0,1):
            page.insert_text(([41,190,296][j],129+17*i),row[j],fontsize=10)
    source.save(str(inp/'sample.pdf'))
    source.close()
    script=Path(__file__).resolve().parents[1]/'scripts'/'parse.py'
    cmd=[sys.executable,'-B',str(script),'--input',str(inp),'--output',str(folder/'output'),
         '--work',str(folder/'work'),'--previews','--ocr-lang','off']
    subprocess.run(cmd,check=True)
    data=json.loads((folder/'output'/'result.json').read_text(encoding='utf-8'))
    page_lines=[b for b in data['blocks'] if b['page']==1]
    ordered=[b['text'] for b in page_lines]
    baseline=[b['text'] for b in sorted(page_lines,key=lambda b:(b['bbox'][1],b['bbox'][0]))]
    table=data['tables'][0]
    last=next(c for c in table['cells'] if c['anchor']=='r3c3')
    assert len(ordered)==len(intended) and ordered==intended
    assert table['grid_anchors'][0]==['r1c1','r1c2','r1c2']
    assert last['text'] is None and sorted(last['alternatives'])==['4.6','4.8']
    assert data['status']=='partial'
    band=data['tables'][1]
    index={c['anchor']:c['text'] for c in band['cells']}
    assert [[index[k] for k in row] for row in band['grid_anchors']]==truth
    md=(folder/'output/reading.md').read_text(encoding='utf8')
    assert all('| '+' | '.join(row)+' |' in md for row in truth)
    print('line positions:',len(intended),'geometry:',sum(a==b for a,b in zip(ordered,intended)),
          'row-major:',sum(a==b for a,b in zip(baseline,intended)), 'span: pass, overlap: flagged, band cells: 15')


if __name__=='__main__':
    demo(Path(sys.argv[1]).resolve())
