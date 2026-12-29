"""Offline regression on the bundled synthetic manuscript and perturbations."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
sys.dont_write_bytecode = True
import revise as editor


HERE = Path(__file__).resolve().parent
DEMO = HERE / "examples"
cases = []


def test(label, outcome):
    if not outcome:
        raise AssertionError(label)
    cases.append(label)


def reject(label, plan, data, message):
    try:
        editor.revise(plan,data)
    except ValueError as err:
        test(label, message in str(err))
        return
    raise AssertionError("should reject " + label)


def run(work):
    root = DEMO / "input"
    data = editor.load(root,None,None)
    meta,files,ids,draft,source = data
    plan = json.loads(editor.read_text(DEMO/"plan.json"))
    raw=files[draft]
    result, _ = editor.revise(plan, data)
    full = result["result"]["text"]
    test("完整段落", full == raw.replace(plan["changes"][0]["before"],"").replace(plan["changes"][1]["before"],"。"))
    test("退让与猜测", not any(t in full for t in ["任何","老化","仅供参考"]))
    test("设计与数据", all(t in full for t in ["未随机","旱季","1.8 NTU 和 2.6 NTU","未达统计学显著性（P=0.31）","建议在雨季复测流量"]))
    test("逐项证据", [e["supports"].split(" ",1)[1] for e in result["evidence"]] == files[source].splitlines())
    clean=deepcopy(plan)
    clean["changes"]=[]
    obj,_=editor.revise(clean, data)
    test("零改动", obj["result"]["text"]==raw and obj["changes"]==[] and obj["status"]["code"]=="success")
    test("引文上下文", "未达统计学显著性" in editor.source_claim({"lines":3,"supports":"显著性"},files,ids,source)["supports"])

    for name,old,new,msg in [
        ("组别互换","滤层甲和乙","滤层乙和甲","组别"),
        ("虚构数字","1.8","8.1","新数字"),
        ("统计极性","未达","已达","关键信息"),
        ("改动锁定句","两站未随机","两站随机","keep"),
        ("吞掉单位","1.8 NTU","1.8 mg","组别"),
        ("颠倒关系","P=","P>","符号"),
        ("锚点不唯一","NTU","NTU²","重复片段"),
        ("锚点不存在","不存在的片段","","找不到")]:
        item={"before":old,"after":new,"refs":[2],"why":"变异校样"}
        reject(name, dict(clean,changes=[item]), data, msg)

    bad=deepcopy(clean)
    bad["keep"]=["建议在雨季复测流量。"]
    bad["changes"]=[{"before":"我们","after":"我们不","why":"变异校样","refs":[4],"verify":"观察锁定片段前的否定词"}]
    reject("紧邻锁外加否定",bad,data,"锁定片段")
    bad=deepcopy(clean)
    bad["evidence"][1]["supports"]="甲为 2.6 NTU，乙为 1.8 NTU。"
    reject("反向摘引",bad,data,"逐字")
    reject("证据越界",dict(clean,evidence=[{"lines":"8-12"}]),data,"越界")
    reject("仅据原稿",dict(clean,evidence=[{"file":draft,"lines":1}]),data,"研究记录")
    reject("重复覆盖",dict(plan,changes=plan["changes"]*2),data,"重叠")
    first=plan["changes"][0]
    reject("越过授权区",dict(plan,only=[first["before"]]),data,"超出 only")
    reject("索引越界",dict(plan,changes=[dict(first,refs=[0])]),data,"refs")
    part,_=editor.revise(dict(plan,only=[first["before"]],changes=[first]),data)
    test("局部授权",part["result"]["text"]==raw.replace(first["before"],""))
    unres,_=editor.revise(dict(plan,uncertainties=["所列复测日期有冲突，暂保留作者原文。"]),data)
    test("冲突披露",unres["status"]["code"]=="partial" and unres["status"]["reason"])
    test("重复定位",editor.locate("A-B-A","A",2)==(4,5))
    repeated="引文\r\n\r\n引文\r\n下文"
    test("按行处理重名和混合换行",editor.edit_span(repeated,{"before":"引文","line":3})==(6,8))
    test("行范围不含段末换行",editor.line_span(repeated,"3-4")== (6,len(repeated)))
    by_line=dict(plan,keep_lines=[1],keep=[],only_lines=[3,5])
    by_line["changes"]=[dict(row,line=n) for row,n in zip(plan["changes"],[3,5])]
    test("逐行授权不改变正文",editor.revise(by_line,data)[0]==result)
    reject("锁定全文行",dict(plan,keep_lines=[3]),data,"keep")
    reject("仅准修改其他行",dict(plan,only_lines=[3]),data,"only")
    reject("授权越界",dict(plan,only_lines=["2-999"]),data,"超出原稿")
    reject("空白行拒绝定位",dict(plan,only_lines=[2]),data,"为空")
    test("允许锁定段间空白",editor.revise(dict(plan,keep_lines=[1,2,4]),data)[0]==result)
    test("空行锁保留混合换行",editor.line_span(repeated,2,locked=True)==(4,6))
    strip_blank={"before":"讨论\n\n","after":"讨论\n","refs":[1],"why":"测试合并空行"}
    reject("保护段间空白",dict(clean,keep=[],keep_lines=[2],changes=[strip_blank]),data,"keep")
    reject("双重授权不扩权",dict(plan,only_lines=[3],only=[first["before"]]),data,"只能选用")
    reject("防止漏写保护字段",dict(plan,only_line=[1]),data,"未识别字段")
    new_files=dict(files)
    new_files[draft]="两组差异不显著。"
    single={"before":"不","after":"","refs":[3],"why":"测试删否定"}
    reject("单字删否定",dict(clean,keep=[],changes=[single]),(meta,new_files,ids,draft,source),"否定")
    preamble="接下来进一步讨论。"
    risk=editor.inspect_edit(preamble+"样本量为 96。",0,len(preamble),"接下来讨论。",result["evidence"],[1],None,1)
    test("不误用下句数值",not risk)
    empty=dict(files)
    empty[source]=""
    obj=editor.missing((meta,empty,ids,draft,source))
    test("缺记录",obj["result"]["text"]==raw and obj["status"]["code"]=="partial")
    empty[draft]=""
    obj=editor.missing((meta,empty,ids,draft,source))
    test("缺原稿",not obj["result"]["text"] and obj["status"]["code"]=="unable_to_determine")

    def call(*args):
        return subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"revise.py"),*args,
                               "--root",str(root),"--plan",str(DEMO/"plan.json"),
                               "--work",str(work),"--out",str(work/"result.json")],
                              capture_output=True,encoding="utf8",timeout=30)
    check=call("check","--summary")
    test("候选回读",check.returncode==0 and json.loads(editor.read_text(work/"review.json"))["candidate"]==result)
    token=json.loads(check.stdout)["confirm"]
    finish=call("finish","--confirm",token)
    before=(work/"result.json").read_bytes()
    test("最终文件",finish.returncode==0 and json.loads(before)==result)
    reply=json.loads(finish.stdout)
    test("自动回读全文与计数",reply["read_back_equal"] and reply["text"]==full and reply["changes"]==2 and reply["evidence"]==4)
    test("拒绝过期摘要",call("finish","--confirm","stale").returncode!=0 and (work/"result.json").read_bytes()==before)
    editor.save(work/"review.json",{"candidate":{},"confirm":token})
    test("拒绝被改写的回读",call("finish","--confirm",token).returncode!=0 and (work/"result.json").read_bytes()==before)
    repeated="保留？\n\n保留？"
    test("仅一处允许编辑",editor.edit_span(repeated,{"before":"保留？"},[(0,3)],[(5,8)])==(5,8))
    test("显式位置不重定向",editor.edit_span(repeated,{"before":"保留？","occurrence":1},[(0,3)])==(0,3))
    text="两轮配对差值的中位数为 −2.1 mm（95% CI −3 至 −1 mm）[9]。另一个终点差异未显著。未检验交互。"
    for label,a,b in [
            ("统计量计算次序","差值的中位数","中位数之差"),
            ("物理单位","2.1 mm","2.1 m"),
            ("端点方向","−3 至 −1","−1 至 −3"),
            ("差值方向","−2.1","+2.1"),
            ("阴性极性","未显著","达到显著"),
            ("状态误读","未检验交互","已检验交互")]:
        try:
            editor.paired_checks(text,text,text.replace(a,b))
        except ValueError:
            test(label,True)
        else:
            raise AssertionError(label)
    editor.paired_checks(text,text,text.replace("未显著","未达显著水平"))
    test("阴性保持",True)
    job={"task":"保留引号内的原话。"}
    log="一号站识别 13 件，二号站识别 17 件。\n复核范围为两站标记的并集。\n建议下一轮随机抽样。"
    old="“留几件看看。”一号站找出 13 件，二号站找出 17 件。我们只看了这些。下一轮我们想再抽几件。"
    new=old.replace("只看了这些","只复核至少一方标记的样件").replace("再抽几件","随机抽样")
    test("没有强制同义改写",not editor.reader_check(job,old,log,new))
    test("空改时提示具体范围与方法",len(editor.reader_check(job,old,log,old))==2)
    for label,proposal in [
            ("原话保护",new.replace("留几件看看","全部保留")),
            ("重复数字对应对象",new.replace("13 件","17 件",1).replace("二号站找出 17","二号站找出 13")),
            ("集合取反",new.replace("至少一方标记","两站共同标记")),
            ("抽取口径",new.replace("随机抽样","便利抽样")),
            ("承诺强度",new.replace("我们想","我们承诺"))]:
        try:
            editor.reader_check(job,old,log,proposal)
        except ValueError:
            test(label,True)
        else:
            raise AssertionError(label)
    try:
        editor.reader_check({"task":"交接原话不许变。"},old,log,new.replace("留几件看看","跳过复核"))
    except ValueError:
        test("否定式保护委托",True)
    else:
        raise AssertionError("否定式保护委托")
    group={"lines":"1-2","supports":files[source].splitlines()[:2]}
    test("逐条引文核对",editor.source_claim(group,files,ids,source)["supports"]=="L1-2 "+"\n".join(files[source].splitlines()[:2]))
    reject("拒绝混入伪摘引",dict(clean,evidence=[dict(group,supports=group["supports"]+["引文不存在"])]),data,"摘引数组")
    for label,num,after,ok in [("计数格式","12","记录12件。",True),("混入其他量词","12","12件和12批",False),
                                  ("句末裸数","12","12件与12",False),("非原数","2","2件",False),
                                  ("新增符号","12","−12件",False)]:
        test(label,editor.stated_count("记录十二件。",after,num)==ok)
    passage="“有八个吗？”登记时有八个。"
    for label,changed,ok in [
            ("仅复述处数字换写","“有八个吗？”登记时有8个。",True),
            ("原话数字不可换写","“有8个吗？”登记时有八个。",False),
            ("改为另一个小数目","“有八个吗？”登记时有两个。",False),
            ("增加十倍","“有八个吗？”登记时有八十个。",False),
            ("中文数量变更","“有八个吗？”登记时有九个。",False),
            ("数字数量变更","“有八个吗？”登记时有80个。",False)]:
        try:
            editor.count_guard(passage,passage,changed)
            editor.reader_check({"task":"原话不动"},passage,passage,changed)
            editor.inspect_edit(passage,0,len(passage),changed,[{"supports":"L1 "+passage}],[1],"计数复核",1)
            allowed=True
        except ValueError:
            allowed=False
        test(label,allowed==ok)
    print(editor.json_text({"passed":len(cases),"checks":cases}))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--work",type=Path,required=True)
    location=parser.parse_args().work
    location.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=location) as d:
        run(Path(d))
