"""Create an original synthetic two-panel diagram. Run in a fresh demo folder."""
import json
from pathlib import Path

from PIL import Image,ImageDraw


def put(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')


def create(root):
    root = Path(root)
    inp,work = root/'input', root/'work'
    if any((root/d).exists() for d in ('input','output','work')):
        raise ValueError('Choose a fresh sandbox for this example')
    inp.mkdir(parents=True)
    work.mkdir()
    navy = '#173a57'
    sky = '#eaf3fa'
    green = '#258770'
    for accepted in (True,False):
        img = Image.new('RGB',(420,176),'white')
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((9,10,410,166),12,sky)
        d.text((25,21),'FEED  /  01' if accepted else 'DRAFT  /  02',navy)
        for x in (72,165):
            d.rounded_rectangle((x-35,60,x+35,130),7,'white',navy,2)
            d.ellipse((x-23,72,x+23,118),green,navy,2)
        d.line((109,94,128,94),navy,2)
        d.line((202,94,249,94),navy,2)
        d.polygon([(244,89),(252,94),(244,100)],navy)
        d.rectangle((263,57,395,132),'white')
        d.text((300,73),'membrane',navy)
        d.text((300,103),'reaction',navy)
        d.ellipse((274,73,289,88),'#a13c57')
        d.rectangle((274,103,289,118),green)
        if not accepted:
            d.rectangle((34,46,75,54),'#962a47')
            d.rectangle((272,71,291,90),'white')
            d.polygon([(281,73),(289,81),(281,88),(274,81)],'#5c54bb')
        img.save(inp/('panel.png' if accepted else 'draft.png'))
    put(inp/'versions.json',{'approved_base':'panel.png','legend_source':'draft.png'})
    (inp/'task.md').write_text('在已确认底版上把第一槽绿色圆心填充改为蓝色 #2064be。接着仅从草稿移入第一行紫色图例标记。保留第二槽、正文、下行图例、管道与背景。',encoding='utf-8')
    put(inp/'case.json',{'case_id':'example-flow','output_contract':{k:{'type':'path','value':v,'required':True}
                         for k,v in [('figure','figure.png'),('comparison','before_after.png'),('changes','changes.md')]}})
    put(work/'plan.json',{'base':'panel.png','why':'采用 versions.json 的已确认底版，draft.png 只供第一行图例。','keep':'第二槽、管道、文字、下行图例和背景',
                          'protect':[[129,59,201,132],[270,96,394,126],[295,68,392,96]],
                          'steps':[{'id':'feed','op':'color','box':[36,58,109,131],'from':green,'seed':[72,95],
                                    'to':'#2064be','note':'第一槽绿色圆心填充改为蓝色，保留描边。'},
                                   {'id':'key','op':'legend','src':'draft.png','box':[272,71,292,91],
                                    'paper':'#ffffff','note':'仅将第一行图例标记换为草稿的紫色菱形，继承第一槽改色。'}]})
    print('Created synthetic input and work/plan.json in', root)


if __name__ == '__main__':
    import sys
    create(sys.argv[1] if len(sys.argv)>1 else 'sample')
