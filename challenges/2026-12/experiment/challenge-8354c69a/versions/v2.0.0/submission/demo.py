"""Synthetic offline call, including source row checks. This example is not used on live cases."""
from __future__ import annotations
import sys,json
from pathlib import Path
from records import dump
from audit import scan,check
from curves import run

def demo(folder):
    src=Path(__file__).resolve().parent/'example'
    work=Path(folder)/'work'; out=Path(folder)/'output'
    scan(src,work,out)
    plan=json.loads((src/'plan.json').read_text('utf8'))
    rows,_=run(src,work,plan)
    row=rows[0]
    if row.get('flags') or row.get('error'): raise ValueError('example inputs changed')
    (out/'traces.csv').write_bytes((work/'traces.csv').read_bytes())
    k,p,w=(round(row[key],6) for key in ('K','P','W_peak'))
    delta=p-4
    result=dict(case_id=json.loads((src/'case.json').read_text('utf8'))['case_id'],status='example_only',
        trend=dict(K_N_per_mm=k,P_N=p,W_to_P_Nmm=w,interpretation=f"归零后 L2–4 从 0 升至 {p} N，L5 回落 1 N。观测最大值在 L{row['peak_line']}。"),
        anomalies=[dict(id='spring',delta_N=delta,beyond_card_tolerance=abs(delta)>.2,
                       judgment='落在登记容限内，不能单凭末点下降判作故障。')],
        causes=['首峰后下降与载荷释放相容，横轴仍增加。缺少夹具日志，无法区别松移、真实响应与传感器扰动。短序列不足以证明失效。'],
        verification=['复核员从 L2–4 扣除 100 mN，乘 0.001 转 N，重算两段梯形面积与直线斜率。比较卡值 4 N，绝对差超过 0.2 N 才标疑。'],
        next_checks=['仅在存档内查原始量程、同夹具时间日志和对照曲线，核对末段变化是否与事件同时发生。缺记录则暂缓机制判断。可用性和工时待确认。'],
        sources=['spring.csv L1–5','task.md L1','plan.json L1','traces.csv'],
        uncertainty=['单条曲线，缺独立对照、批次和量程。'],changes=['mN 乘 0.001，再扣首值。保留四点。'])
    dump(out/'result.json',result)
    assert check(src,out)==0
    print(result['trend'])

if __name__=='__main__': demo(sys.argv[1] if len(sys.argv)>1 else 'work/example')

