"""Build an offline, fictional three-paragraph editing exercise. No official text."""
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
import json
import sys

NS="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
OPC="http://schemas.openxmlformats.org/package/2006/relationships"
CT="application/vnd.openxmlformats-officedocument.wordprocessingml."
MARKS={
    "E01": ("【E01】","在具体的操作实施方面，","我们拟在零点复核通过后，","再对 3 台温度计进行校准。校准工作尚未开展。"),
    "E02": ("E02　","从结果方面来看，","湿态下，A 膜的断裂应变高于 B 膜。","从干态结果来看，两者未见显著差异。"),
    "E03": ("","It is important to note that ","Lane (2021) proposed a coding scheme. ","The invented exchange below serves as an illustration of that scheme and provides no evidence of uptake.")
}

def r(s,y=False,b=False):
    style=('<w:b/>' if b else '')+('<w:highlight w:val="yellow"/>' if y else '')
    return '<w:r><w:rPr>'+style+'</w:rPr><w:t xml:space="preserve">'+escape(s)+'</w:t></w:r>'

def para(s,title=False):
    return '<w:p>'+r(s,b=title)+'</w:p>'

def build(folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    doc=folder/"exercise.docx"
    config=folder/"settings.json"
    if doc.exists() or config.exists():raise ValueError("choose a new exercise directory")
    text=para("局部改写练习",True)+para("三段摘自不同的虚构文稿。只改编号段，保留各自语言。文献标记仅供练习。")
    text+='<w:tbl><w:tblPr><w:tblW w:type="dxa" w:w="9360"/></w:tblPr><w:tblGrid><w:gridCol w:w="1280"/><w:gridCol w:w="8080"/></w:tblGrid>'
    for i,brief in [("目标","编辑委托"),("E01","删空泛开场，保留启动条件和进度。"),
                    ("E02","压缩重复框架，保留比较方向与显著性。"),("E03","Use English. Follow the comment in the manuscript.")]:
        text+='<w:tr>'
        for s,width in [(i,1280),(brief,8080)]:
            text+='<w:tc><w:tcPr><w:tcW w:type="dxa" w:w="%s"/></w:tcPr>'%width+para(s,i=="目标")+'</w:tc>'
        text+='</w:tr>'
    text+='</w:tbl>'+para("材料节选",True)
    for i,(marker,a,b,c) in MARKS.items():
        text+='<w:p>'+r(marker,b=True)
        if i=="E03":text+='<w:commentRangeStart w:id="7"/>'
        text+=r(a[:3],True)+r(a[3:],True)+r(b)
        if i=="E03":text+='<w:commentRangeEnd w:id="7"/><w:r><w:commentReference w:id="7"/></w:r>'
        text+=r(c)+'</w:p>'
    text+='<w:p>'+r("编辑说明保持原样。",True)+'</w:p>'
    text+='<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:bottom="1440" w:left="1440" w:right="1440"/></w:sectPr>'
    parts={
        "[Content_Types].xml":'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="'+CT+'document.main+xml"/><Override PartName="/word/comments.xml" ContentType="'+CT+'comments+xml"/><Override PartName="/word/styles.xml" ContentType="'+CT+'styles+xml"/></Types>',
        "_rels/.rels":f'<Relationships xmlns="{OPC}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels":f'<Relationships xmlns="{OPC}"><Relationship Id="rId1" Type="{REL}/comments" Target="comments.xml"/><Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/></Relationships>',
        "word/document.xml":f'<w:document xmlns:w="{NS}"><w:body>{text}</w:body></w:document>',
        "word/styles.xml":f'<w:styles xmlns:w="{NS}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="SimSun"/><w:sz w:val="24"/></w:rPr></w:style></w:styles>',
        "word/comments.xml":f'<w:comments xmlns:w="{NS}"><w:comment w:id="7" w:author="Editor">'+para("E03 Keep the citation on the proposal. The exchange was invented.")+'</w:comment></w:comments>'
    }
    with ZipFile(doc,"w") as z:
        for name,value in parts.items():
            z.writestr(ZipInfo(name),value.encode("utf-8"),compress_type=ZIP_DEFLATED)
    config.write_text(json.dumps(dict(count=3,genre="独立摘录",language="auto",locks={"E01":["零点复核通过后"],"E03":["Lane (2021)"]}),ensure_ascii=False),"utf-8")
    return doc



def exercise(work):
    """Replay a hand-edited fixture, including deliberate changes that should not pass."""
    from paper import input_case,read_once,compose,save,splitrows,digest
    from argparse import Namespace
    doc=build(work)
    case=input_case(Namespace(input=doc,find=[],config=work/"settings.json",case="Practice"))
    raw="""E01 || 零点复核通过后，我们拟校准 3 台温度计。校准工作尚未开展。 || 先写启动条件，仍是计划，未开始校准。
E02 || 湿态下，A 膜的断裂应变高于 B 膜。干态下，两者未见显著差异。 || 对照两种条件，干态未见显著差异不等于相等。
E03 || Lane (2021) proposed a coding scheme. The invented exchange below illustrates that scheme but provides no evidence of uptake. || Keep the citation with the proposal and the limits on the fictional illustration."""
    (work/"copy.txt").write_text(raw+"\n","utf8")
    rows=splitrows(raw)
    result=save(case,rows,work/"result.json")
    assert result["status"]=="成功"
    assert result["evidence"]["targets"]["E03"]["marker"]["source"]=="comment"
    assert digest(doc)==result["evidence"]["input_sha256"]["word"]
    for i,x,y in [("E01","3 台","5 台"),("E01","零点复核通过后","复核前"),("E03","2021","2017")]:
        bad=splitrows(raw.replace(x,y))
        output=compose(case,bad)
        assert output["status"]=="部分完成"
        assert not output["result"][i]["replacement"]
        assert sum(bool(q["replacement"]) for q in output["result"].values())==2
    print("本地练习通过。原件未改，三种错误各自隔离。")

if __name__=="__main__":exercise(Path(sys.argv[1]))
