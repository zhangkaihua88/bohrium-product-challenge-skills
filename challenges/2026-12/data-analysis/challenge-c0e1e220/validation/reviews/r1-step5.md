
> build 路 step-5
鎴戜細鍏堣鍙?Skill銆佽剼鏈€佸弬鑰冩枃妗ｅ拰 5 涓湡瀹炴渚嬶紝鍐嶈繍琛岀幇鏈夐噾鏍囧噯澶嶆牳涓庡紓甯歌緭鍏ユ祴璇曪紝骞堕拡瀵圭枒鐐规瀯閫犳渶灏忓弽渚嬨€?
鉁?Glob "submission/**/*" 28 matches
> build 路 step-5
鈫?Read submission/scripts/stat_analysis.py 
> build 路 step-5
鈫?Read submission/scripts/stat_case.py 
> build 路 step-5
鈫?Read submission/scripts/contract.py 
> build 路 step-5
鈫?Read submission/scripts/stat_io.py 
> build 路 step-5
鈫?Read submission/scripts/check_result.py 
> build 路 step-5
鈫?Read submission/SKILL.md 
> build 路 step-5
鈫?Read validation/verify_stats.py 
> build 路 step-5
鈫?Read validation/robustness.py 
> build 路 step-5
鈫?Read submission/references/statistical_methods.md 
> build 路 step-5
鈫?Read submission/references/output_contract.md 
> build 路 step-5
鈫?Read submission/references/seven_checks.md 
> build 路 step-5
鈫?Read submission/references/pitfalls.md 
> build 路 step-5
鉁?Glob "validation/trials/**/*" 81 matches
> build 路 step-5
鈿?execute {"code":"const r = await tools.shell({command:\"python validation/verify_stats.py\",timeout:120000}); return r;"} 
> build 路 step-5
$ python validation/verify_stats.py
concrete   OK
edge       OK
iris       OK
readings   OK
wine       OK
total mismatches: 0
> build 路 step-5
$ python validation/robustness.py
bad_json       exit=0 parseable=True status=failed OK
gbk            exit=0 parseable=True status=partial OK
header_only    exit=0 parseable=True status=insufficient_input OK
missing_data   exit=0 parseable=True status=insufficient_input OK
no_data        exit=0 parseable=True status=insufficient_input OK
zero_var       exit=0 parseable=True status=partial OK
robustness failures: 0
> build 路 step-5
$ python -c "import json,pathlib; p=pathlib.Path('validation/trials');
for d in sorted(p.iterdir()):
 c=json.loads((d/'input/case.json').read_text(encoding='utf-8-sig')); r=json.loads((d/'output/result.json').read_text(encoding='utf-8-sig')); q=r['canonical']; print('\nCASE',d.name); print('case',json.dumps(c,ensure_ascii=False)); print('task',(d/'input/task.md').read_text(encoding='utf-8-sig')); print('plan',q.get('plan'),'status',r.get('status'),'missing',r.get('output_contract_echo',{}).get('missing_required')); print('tests',q.get('tests')); print('effect',q.get('effect_sizes')); print('ci',q.get('confidence_intervals')); print('cleaning',q.get('cleaning')); print('anomalies',q.get('anomalies')); print('uncertainty',q.get('uncertainty')); print('interp',q.get('interpretation'))"
CASE concrete
case {"case_id": "concrete-age", "data": {"path": "source.csv"}, "data_dictionary": {"strength": {"label": "Compressive strength", "unit": "MPa", "type": "numeric"}, "water": {"label": "Water content", "unit": "kg/m3", "type": "numeric"}, "age": {"label": "Age", "unit": "days", "type": "integer", "role": "group"}}, "group_column": "age", "value_column": "strength", "cleaning": {"where": [{"column": "age", "op": "in", "value": [7, 28]}]}, "output_contract": {"schema": {"type": "object", "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"}, "effect_sizes": {"type": "object"}, "confidence_intervals": {"type": "object"}, "assumptions": {"type": "object"}, "interpretation": {"type": "string", "minLength": 40}, "cleaned_table": {"type": "string", "format": "csv"}, "code": {"type": "string", "format": "py"}, "figures": {"type": "array"}, "sources": {"type": "array", "minItems": 1}, "uncertainty": {"type": "array", "minItems": 1}, "anomalies": {"type": "array"}, "change_log": {"type": "array", "minItems": 1}, "quality_checks": {"type": "object"}, "missing_values": {"type": "object"}, "outliers": {"type": "object"}, "duplicates": {"type": "object"}, "retained_n": {"type": "integer"}}, "required": ["case_id", "status", "descriptive_statistics", "test_results", "effect_sizes", "confidence_intervals", "assumptions", "interpretation", "cleaned_table", "code", "figures", "sources", "uncertainty", "anomalies", "change_log", "quality_checks", "missing_values", "outliers", "duplicates", "retained_n"]}}}
task Analyze the case concrete: descriptive statistics, assumption checks, a design-matched test, effect size and 95% confidence interval, and a plain interpretation. Report missing values, outliers and duplicates.

plan {'kind': 'compare', 'group': 'age', 'value': 'strength', 'value2': None, 'reason': "grouping variable 'age' with numeric response 'strength'"} status success missing []
tests {'method': 'Welch two-sample t-test', 'statistic': 7.2173, 'p_value': 0.0, 'alternative': 'two-sided (mean_a - mean_b)'}
effect {'cohens_d': 0.7286, 'cohens_d_ci95': {'level': 0.95, 'low': 0.5252, 'high': 0.932, 'method': 'Hedges & Olkin normal approx.'}, 'hedges_g': 0.7276, 'magnitude': 'medium', 'direction': '28 minus 7'}
ci {'difference_ci95': {'level': 0.95, 'estimate': 10.6979, 'low': 7.7756, 'high': 13.6202, 'se': 1.4823, 'df': 206.268, 'method': 'Welch mean difference'}, 'group_mean_ci95': {'28': {'level': 0.95, 'low': 35.3458, 'high': 38.1511, 'method': 't interval', 'df': 424}, '7': {'level': 0.95, 'low': 23.4794, 'high': 28.6218, 'method': 't interval', 'df': 125}}}
cleaning {'rows_in': 551, 'rows_kept': 551, 'duplicate_rows_exact': 10, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [27, 30, 36, 38, 50, 53, 59, 61, 64, 340], 'missing_by_column': {'age': 0, 'strength': 0}, 'missing_ratio_by_column': {'age': 0.0, 'strength': 0.0}}
anomalies []
uncertainty ['10 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.']
interp {'text': "Groups compared: 28 (n=425), 7 (n=126). Group means: 28=36.7485 MPa, 7=26.0506 MPa. Test: Welch two-sample t-test (statistic=7.2173, p=0.0); variance check: Brown-Forsythe (median-centred Levene) p=0.6687. The difference is statistically significant at alpha=0.05. Effect size: {'cohens_d': 0.7286, 'cohens_d_ci95': {'level': 0.95, 'low': 0.5252, 'high': 0.932, 'method': 'Hedges & Olkin normal approx.'}, 'hedges_g': 0.7276, 'magnitude': 'medium'}. Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.", 'statistical_significance': 'not significant at alpha=0.05', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['Welch t-test does not assume equal variances', 'multiple outcomes were not corrected for multiplicity']}

CASE edge
case {"case_id": "edge-synthetic", "data": {"path": "edge.csv"}, "group_column": "group", "value_column": "value", "output_contract": {"schema": {"type": "object", "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"}, "effect_sizes": {"type": "object"}, "confidence_intervals": {"type": "object"}, "assumptions": {"type": "object"}, "interpretation": {"type": "string", "minLength": 40}, "cleaned_table": {"type": "string", "format": "csv"}, "code": {"type": "string", "format": "py"}, "figures": {"type": "array"}, "sources": {"type": "array", "minItems": 1}, "uncertainty": {"type": "array", "minItems": 1}, "anomalies": {"type": "array"}, "change_log": {"type": "array", "minItems": 1}, "quality_checks": {"type": "object"}, "missing_values": {"type": "object"}, "outliers": {"type": "object"}, "duplicates": {"type": "object"}}, "required": ["case_id", "status", "descriptive_statistics", "test_results", "effect_sizes", "confidence_intervals", "assumptions", "interpretation", "cleaned_table", "code", "figures", "sources", "uncertainty", "anomalies", "change_log", "quality_checks", "missing_values", "outliers", "duplicates"]}}}
task Analyze the case edge: descriptive statistics, assumption checks, a design-matched test, effect size and 95% confidence interval, and a plain interpretation. Report missing values, outliers and duplicates.

plan {'kind': 'compare', 'group': 'group', 'value': 'value', 'value2': None, 'reason': "grouping variable 'group' with numeric response 'value'"} status partial missing []
tests {'method': 'none', 'reason': 'at least one group has n<3; no inference performed (too few observations for a stable test)', 'statistic': None, 'p_value': None}
effect {}
ci {}
cleaning {'rows_in': 15, 'rows_kept': 15, 'duplicate_rows_exact': 5, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [8, 9, 10, 11, 12], 'missing_by_column': {'group': 0, 'value': 2}, 'missing_ratio_by_column': {'group': 0.0, 'value': 0.13333333333333333}}
anomalies []
uncertainty ['5 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.', 'group(s) with n<3: B']
interp {'text': 'Groups compared: A (n=7), B (n=1), C (n=5). Group means: A=12.6571, B=99.0, C=7.0. No inferential test: at least one group has n<3; no inference performed (too few observations for a stable test). Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.', 'statistical_significance': 'not assessed', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['the measurement unit was not supplied in the data dictionary', 'multiple outcomes were not corrected for multiplicity']}

CASE iris
case {"case_id": "iris-compare", "data": {"path": "source.data", "header": false, "delimiter": ",", "columns": ["sepal_length", "sepal_width", "petal_length", "petal_width", "species"]}, "data_dictionary": {"path": "fields.json"}, "group_column": "species", "value_column": "petal_width", "output_contract": {"schema": {"type": "object", "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"}, "effect_sizes": {"type": "object"}, "confidence_intervals": {"type": "object"}, "assumptions": {"type": "object"}, "interpretation": {"type": "string", "minLength": 40}, "cleaned_table": {"type": "string", "format": "csv"}, "code": {"type": "string", "format": "py"}, "figures": {"type": "array"}, "sources": {"type": "array", "minItems": 1}, "uncertainty": {"type": "array", "minItems": 1}, "anomalies": {"type": "array"}, "change_log": {"type": "array", "minItems": 1}, "quality_checks": {"type": "object"}, "missing_values": {"type": "object"}, "outliers": {"type": "object"}, "duplicates": {"type": "object"}}, "required": ["case_id", "status", "descriptive_statistics", "test_results", "effect_sizes", "confidence_intervals", "assumptions", "interpretation", "cleaned_table", "code", "figures", "sources", "uncertainty", "anomalies", "change_log", "quality_checks", "missing_values", "outliers", "duplicates"]}}}
task Analyze the case iris: descriptive statistics, assumption checks, a design-matched test, effect size and 95% confidence interval, and a plain interpretation. Report missing values, outliers and duplicates.

plan {'kind': 'compare', 'group': 'species', 'value': 'petal_width', 'value2': None, 'reason': "grouping variable 'species' with numeric response 'petal_width'"} status success missing []
tests {'method': 'One-way ANOVA', 'statistic': 960.0071, 'p_value': 0.0, 'alternative': 'any group mean differs'}
effect {'eta_squared': 0.9289, 'omega_squared': 0.9985, 'magnitude': 'large', 'eta_squared_ci95': {'level': 0.95, 'low': 0.9134, 'high': 0.9461, 'method': 'percentile bootstrap (seed 20261211, B=2000)'}}
ci {'group_mean_ci95': {'Iris-setosa': {'level': 0.95, 'low': 0.216, 'high': 0.276, 'method': 't interval', 'df': 49}, 'Iris-versicolor': {'level': 0.95, 'low': 1.2698, 'high': 1.3822, 'method': 't interval', 'df': 49}, 'Iris-virginica': {'level': 0.95, 'low': 1.9479, 'high': 2.1041, 'method': 't interval', 'df': 49}}}
cleaning {'rows_in': 150, 'rows_kept': 150, 'duplicate_rows_exact': 1, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [142], 'missing_by_column': {'species': 0, 'petal_width': 0}, 'missing_ratio_by_column': {'species': 0.0, 'petal_width': 0.0}}
anomalies []
uncertainty ['1 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.']
interp {'text': "Groups compared: Iris-setosa (n=50), Iris-versicolor (n=50), Iris-virginica (n=50). Group means: Iris-setosa=0.246 cm, Iris-versicolor=1.326 cm, Iris-virginica=2.026 cm. Test: One-way ANOVA (statistic=960.0071, p=0.0); variance check: Brown-Forsythe (median-centred Levene) p=0.0. The difference is statistically significant at alpha=0.05. Effect size: {'eta_squared': 0.9289, 'omega_squared': 0.9985, 'magnitude': 'large', 'eta_squared_ci95': {'level': 0.95, 'low': 0.9134, 'high': 0.9461, 'method': 'percentile bootstrap (seed 20261211, B=2000)'}}. Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.", 'statistical_significance': 'not significant at alpha=0.05', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['multiple outcomes were not corrected for multiplicity']}

CASE readings
case {"case_id": "readings-arm", "data": {"path": "readings.tsv", "delimiter": "\t"}, "data_dictionary": {"arm": {"label": "Treatment", "role": "group"}, "vial": {"label": "Vial", "type": "string", "role": "experimental_unit"}, "signal": {"label": "Signal change", "unit": "mV", "type": "numeric"}}, "group_column": "arm", "value_column": "signal", "cleaning": {"missing_tokens": ["NA"]}, "output_contract": {"schema": {"type": "object", "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"}, "effect_sizes": {"type": "object"}, "confidence_intervals": {"type": "object"}, "assumptions": {"type": "object"}, "interpretation": {"type": "string", "minLength": 40}, "cleaned_table": {"type": "string", "format": "csv"}, "code": {"type": "string", "format": "py"}, "figures": {"type": "array"}, "sources": {"type": "array", "minItems": 1}, "uncertainty": {"type": "array", "minItems": 1}, "anomalies": {"type": "array"}, "change_log": {"type": "array", "minItems": 1}, "quality_checks": {"type": "object"}, "missing_values": {"type": "object"}, "outliers": {"type": "object"}, "duplicates": {"type": "object"}}, "required": ["case_id", "status", "descriptive_statistics", "test_results", "effect_sizes", "confidence_intervals", "assumptions", "interpretation", "cleaned_table", "code", "figures", "sources", "uncertainty", "anomalies", "change_log", "quality_checks", "missing_values", "outliers", "duplicates"]}}}
task Analyze the case readings: descriptive statistics, assumption checks, a design-matched test, effect size and 95% confidence interval, and a plain interpretation. Report missing values, outliers and duplicates.

plan {'kind': 'compare', 'group': 'arm', 'value': 'signal', 'value2': None, 'reason': "grouping variable 'arm' with numeric response 'signal'"} status success missing []
tests {'method': 'Welch two-sample t-test', 'statistic': -4.2953, 'p_value': 0.0192, 'alternative': 'two-sided (mean_a - mean_b)'}
effect {'cohens_d': -3.5071, 'cohens_d_ci95': {'level': 0.95, 'low': -6.0563, 'high': -0.9579, 'method': 'Hedges & Olkin normal approx.'}, 'hedges_g': -2.8057, 'magnitude': 'large', 'direction': 'Control minus Low dose'}
ci {'difference_ci95': {'level': 0.95, 'estimate': -2.9, 'low': -4.9438, 'high': -0.8562, 'se': 0.6752, 'df': 3.295, 'method': 'Welch mean difference'}, 'group_mean_ci95': {'Control': {'level': 0.95, 'low': -4.4841, 'high': 0.4841, 'method': 't interval', 'df': 2}, 'Low dose': {'level': 0.95, 'low': -0.6059, 'high': 2.4059, 'method': 't interval', 'df': 2}}}
cleaning {'rows_in': 6, 'rows_kept': 6, 'duplicate_rows_exact': 0, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [], 'missing_by_column': {'arm': 0, 'signal': 0}, 'missing_ratio_by_column': {'arm': 0.0, 'signal': 0.0}}
anomalies []
uncertainty ["repeated readings averaged within experimental unit 'vial'; 6 independent units contribute to the test"]
interp {'text': "Groups compared: Control (n=3), Low dose (n=3). Group means: Control=-2.0 mV, Low dose=0.9 mV. Test: Welch two-sample t-test (statistic=-4.2953, p=0.0192); variance check: Brown-Forsythe (median-centred Levene) p=0.5398. The difference is statistically significant at alpha=0.05. Effect size: {'cohens_d': -3.5071, 'cohens_d_ci95': {'level': 0.95, 'low': -6.0563, 'high': -0.9579, 'method': 'Hedges & Olkin normal approx.'}, 'hedges_g': -2.8057, 'magnitude': 'large'}. Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.", 'statistical_significance': 'significant at alpha=0.05', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['Welch t-test does not assume equal variances', 'multiple outcomes were not corrected for multiplicity']}

CASE wine
case {"case_id": "wine-cultivar", "source": {"path": "source.sqlite", "table": "wine_chemistry", "query": "SELECT rowid AS record_id, cultivar, alcohol, malic_acid, color_intensity, proline FROM wine_chemistry WHERE malic_acid >= 1.0 ORDER BY rowid"}, "data_dictionary": {"record_id": {"role": "identifier"}, "cultivar": {"role": "group"}, "alcohol": {"label": "Alcohol", "type": "number"}, "malic_acid": {"label": "Malic Acid", "type": "number"}, "color_intensity": {"label": "Color Intensity", "type": "number"}, "proline": {"label": "Proline", "type": "number"}}, "group_column": "cultivar", "value_column": "proline", "output_contract": {"schema": {"type": "object", "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"}, "effect_sizes": {"type": "object"}, "confidence_intervals": {"type": "object"}, "assumptions": {"type": "object"}, "interpretation": {"type": "string", "minLength": 40}, "cleaned_table": {"type": "string", "format": "csv"}, "code": {"type": "string", "format": "py"}, "figures": {"type": "array"}, "sources": {"type": "array", "minItems": 1}, "uncertainty": {"type": "array", "minItems": 1}, "anomalies": {"type": "array"}, "change_log": {"type": "array", "minItems": 1}, "quality_checks": {"type": "object"}, "missing_values": {"type": "object"}, "outliers": {"type": "object"}, "duplicates": {"type": "object"}, "sql_query": {"type": "string"}}, "required": ["case_id", "status", "descriptive_statistics", "test_results", "effect_sizes", "confidence_intervals", "assumptions", "interpretation", "cleaned_table", "code", "figures", "sources", "uncertainty", "anomalies", "change_log", "quality_checks", "missing_values", "outliers", "duplicates", "sql_query"]}}}
task Analyze the case wine: descriptive statistics, assumption checks, a design-matched test, effect size and 95% confidence interval, and a plain interpretation. Report missing values, outliers and duplicates.

plan {'kind': 'compare', 'group': 'cultivar', 'value': 'proline', 'value2': None, 'reason': "grouping variable 'cultivar' with numeric response 'proline'"} status success missing []
tests {'method': 'One-way ANOVA', 'statistic': 198.3504, 'p_value': 0.0, 'alternative': 'any group mean differs'}
effect {'eta_squared': 0.7037, 'omega_squared': 0.9947, 'magnitude': 'large', 'eta_squared_ci95': {'level': 0.95, 'low': 0.6378, 'high': 0.7718, 'method': 'percentile bootstrap (seed 20261211, B=2000)'}}
ci {'group_mean_ci95': {'1': {'level': 0.95, 'low': 1057.9832, 'high': 1173.4405, 'method': 't interval', 'df': 58}, '2': {'level': 0.95, 'low': 480.8385, 'high': 560.1456, 'method': 't interval', 'df': 62}, '3': {'level': 0.95, 'low': 596.4751, 'high': 663.3165, 'method': 't interval', 'df': 47}}}
cleaning {'rows_in': 170, 'rows_kept': 170, 'duplicate_rows_exact': 0, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [], 'missing_by_column': {'cultivar': 0, 'proline': 0}, 'missing_ratio_by_column': {'cultivar': 0.0, 'proline': 0.0}}
anomalies []
uncertainty []
interp {'text': "Groups compared: 1 (n=59), 2 (n=63), 3 (n=48). Group means: 1=1115.7119, 2=520.4921, 3=629.8958. Test: One-way ANOVA (statistic=198.3504, p=0.0); variance check: Brown-Forsythe (median-centred Levene) p=0.0003. The difference is statistically significant at alpha=0.05. Effect size: {'eta_squared': 0.7037, 'omega_squared': 0.9947, 'magnitude': 'large', 'eta_squared_ci95': {'level': 0.95, 'low': 0.6378, 'high': 0.7718, 'method': 'percentile bootstrap (seed 20261211, B=2000)'}}. Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.", 'statistical_significance': 'not significant at alpha=0.05', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['the measurement unit was not supplied in the data dictionary', 'multiple outcomes were not corrected for multiplicity']}
> build 路 step-5
鐜版湁 5 涓渚嬬殑 scipy/pandas 澶嶆牳鍜?6 涓紓甯告祴璇曞潎閫氳繃锛屼絾鐪熷疄杈撳嚭閲屽凡鍙戠幇涓や釜鐩存帴鐭涚浘锛歚iris`/`wine` 鐨?蠅虏 澶т簬 1锛屼笖 `concrete`/`iris`/`wine` 鐨?p 鍊艰鍥涜垗浜斿叆鎴?0 鍚庯紝鏂囨湰鍗寸О鈥滀笉鏄捐憲鈥濄€傛垜浼氱户缁敤鏈€灏忓弽渚嬬‘璁ゅ奖鍝嶈寖鍥淬€?
$ python -c "from pathlib import Path; print(Path('validation/trials/readings/input/readings.tsv').read_text(encoding='utf-8')); print(Path('validation/trials/edge/input/edge.csv').read_text(encoding='utf-8'))"
arm	vial	signal
Control	01	-4
Control	01	-2
Control	1	-1
Control	02	-2
Low dose	A	-0.3
Low dose	B	0.2
Low dose	B	0.4
Low dose	C	0.9
Long exposure	A	1
Long exposure	B	NA
Long exposure	B	1.8
Long exposure	C	2.2

group,value
A,12.0
A,13.5
A,11.2
A,14.0
A,12.8
A,13.1
B,99.0
C,7.0
C,7.0
C,7.0
C,7.0
C,7.0
A,12.0
A,
A,NA
> build 路 step-5
$ python -c "import subprocess,sys,pathlib,hashlib,shutil; base=pathlib.Path('validation/trials/readings'); env=dict(__import__('os').environ); env['STATS_SKIP_FIG']='1';
for n in ('a','b'):
 subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(base/'input/case.json'),'--out',str(base/n),'--work',str(base/n)],env=env,capture_output=True)
a,b=base/'a',base/'b'; print([(str(p.relative_to(a)),hashlib.sha256(p.read_bytes()).hexdigest()==hashlib.sha256((b/p.relative_to(a)).read_bytes()).hexdigest()) for p in a.rglob('*') if p.is_file()])"
[('cleaned.csv', True), ('result.json', True), ('run-manifest.json', True), ('code\\contract.py', True), ('code\\plan.json', True), ('code\\stat_analysis.py', True), ('code\\stat_case.py', True), ('code\\stat_io.py', True)]
> build 路 step-5
$ python -c "import subprocess,sys,pathlib,hashlib; base=pathlib.Path('validation/trials/readings');
for n in ('c','d'):
 subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(base/'input/case.json'),'--out',str(base/n),'--work',str(base/n)],capture_output=True)
a,b=base/'c',base/'d'; print([(str(p.relative_to(a)),hashlib.sha256(p.read_bytes()).hexdigest()==hashlib.sha256((b/p.relative_to(a)).read_bytes()).hexdigest()) for p in a.rglob('*') if p.is_file()])"
[('cleaned.csv', True), ('result.json', True), ('run-manifest.json', False), ('code\\contract.py', True), ('code\\plan.json', True), ('code\\stat_analysis.py', True), ('code\\stat_case.py', True), ('code\\stat_io.py', True), ('figures\\fig1.pdf', False), ('figures\\fig1.png', True), ('figures\\fig1.svg', False), ('figures\\fig1_caption.txt', True)]
> build 路 step-5
$ python -c "import pathlib,difflib,re; b=pathlib.Path('validation/trials/readings'); a=(b/'c/figures/fig1.svg').read_text(); c=(b/'d/figures/fig1.svg').read_text(); print('\n'.join(list(difflib.unified_diff(a.splitlines(),c.splitlines()))[:20])); print((b/'c/run-manifest.json').read_text())"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    import pathlib,difflib,re; b=pathlib.Path('validation/trials/readings'); a=(b/'c/figures/fig1.svg').read_text(); c=(b/'d/figures/fig1.svg').read_text(); print('\n'.join(list(difflib.unified_diff(a.splitlines(),c.splitlines()))[:20])); print((b/'c/run-manifest.json').read_text())
                                                                               ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^
  File "C:\Python313\Lib\pathlib\_local.py", line 546, in read_text
    return PathBase.read_text(self, encoding, errors, newline)
           ~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Python313\Lib\pathlib\_abc.py", line 633, in read_text
    return f.read()
           ~~~~~~^^
UnicodeDecodeError: 'gbk' codec can't decode byte 0x92 in position 9637: illegal multibyte sequence
> build 路 step-5
$ python -c "import pathlib,difflib,json; b=pathlib.Path('validation/trials/readings'); a=(b/'c/figures/fig1.svg').read_text(encoding='utf-8'); c=(b/'d/figures/fig1.svg').read_text(encoding='utf-8'); print('\n'.join(list(difflib.unified_diff(a.splitlines(),c.splitlines()))[:16])); print((b/'c/run-manifest.json').read_text())"
--- 

+++ 

@@ -6,7 +6,7 @@

   <rdf:RDF xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:cc="http://creativecommons.org/ns#" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <cc:Work>
     <dc:type rdf:resource="http://purl.org/dc/dcmitype/StillImage"/>
-    <dc:date>2026-12-11T21:01:59.901063</dc:date>
+    <dc:date>2026-12-11T21:02:02.811159</dc:date>
     <dc:format>image/svg+xml</dc:format>
     <dc:creator>
      <cc:Agent>
@@ -41,12 +41,12 @@

     <g id="xtick_1">
      <g id="line2d_1">
       <defs>
-       <path id="mb880022575" d="M 0 0 
{
  "case_id": "readings-arm",
  "script_version": "1.0.0",
  "alpha": 0.05,
  "bootstrap_seed": 20261211,
  "inputs": [
    {
      "path": "readings.tsv",
      "role": "primary",
      "sha256": "ac963be5af06b2af114835a49ace77e8517f20ea72bd8e17043306346fcefd37",
      "rows": 12,
      "columns": [
        "arm",
        "vial",
        "signal"
      ],
      "query": null,
      "table": "readings",
      "kind": "file"
    }
  ],
  "outputs": [
    {
      "path": "cleaned.csv",
      "sha256": "611cd3fd3e57fbc03dd3fd8aaa15a3d494d9656aee24f649e4222c7003b72614",
      "bytes": 132
    },
    {
      "path": "code/contract.py",
      "sha256": "17123acdc5ab639f63601dab98a9fcc8aeb64983f3076a39e0027b8c382fef0b",
      "bytes": 16257
    },
    {
      "path": "code/plan.json",
      "sha256": "6dd6b8453a6272fb1e613cc8b1c865ecda9cee6251ddbc6b20afc191289dc61b",
      "bytes": 156
    },
    {
      "path": "code/stat_analysis.py",
      "sha256": "64356ee5c51411f85161d2f4b959d9501b535e2920516110e26fde9e717facc4",
      "bytes": 21720
    },
    {
      "path": "code/stat_case.py",
      "sha256": "7cce78f17d5aa557d3bb654eeaf29e01e9754ecc897b8f5c85d59a63114debbb",
      "bytes": 46487
    },
    {
      "path": "code/stat_io.py",
      "sha256": "5d99e64561b0704fc69e6adfdf34a13e6c48b4ea98b6f72f49c3175b4b1dc27c",
      "bytes": 16320
    },
    {
      "path": "figures/fig1.pdf",
      "sha256": "42f4894a1b7d7af2e6f6cfb22e2120bd697c894ef3a5c2853318d097b0b4fb8b",
      "bytes": 13488
    },
    {
      "path": "figures/fig1.png",
      "sha256": "17555492d48c9973ac579544a0086173117c549a653dfdd171dcb060eeccdf40",
      "bytes": 41124
    },
    {
      "path": "figures/fig1.svg",
      "sha256": "fbee5abb3a1712a4974d3b58a9fb0e659df8ef76aecb7021190a5dd3044df068",
      "bytes": 24001
    },
    {
      "path": "figures/fig1_caption.txt",
      "sha256": "1524b773ac81f9b95a6d10453cb666ee2af710432d2053f6ccb0ae6c8c8a242c",
      "bytes": 192
    }
  ],
  "environment": {
    "python": "3.13.1",
    "numpy": "2.5.1",
    "scipy": "unknown",
    "matplotlib": "3.11.2"
  }
}
> build 路 step-5
$ python -c "import pandas as pd,json,pathlib; from scipy import stats; import statsmodels.stats.oneway as so; b=pathlib.Path('validation/trials/wine/output'); df=pd.read_csv(b/'cleaned.csv'); g=[x.proline.tolist() for _,x in df.groupby('cultivar')]; print('classical',stats.f_oneway(*g)); print('Welch',so.anova_oneway(g,use_var='unequal')); print('BF',stats.levene(*g,center='median')); r=json.loads((b/'result.json').read_text()); c=r['canonical']; print('assumptions',c['assumptions']); print('uncertainty',c['uncertainty'])"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    import pandas as pd,json,pathlib; from scipy import stats; import statsmodels.stats.oneway as so; b=pathlib.Path('validation/trials/wine/output'); df=pd.read_csv(b/'cleaned.csv'); g=[x.proline.tolist() for _,x in df.groupby('cultivar')]; print('classical',stats.f_oneway(*g)); print('Welch',so.anova_oneway(g,use_var='unequal')); print('BF',stats.levene(*g,center='median')); r=json.loads((b/'result.json').read_text()); c=r['canonical']; print('assumptions',c['assumptions']); print('uncertainty',c['uncertainty'])
                                                               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
ModuleNotFoundError: No module named 'statsmodels'
> build 路 step-5
$ python -c "import pandas as pd,json,pathlib,math; from scipy import stats; b=pathlib.Path('validation/trials/wine/output'); df=pd.read_csv(b/'cleaned.csv'); g=[x.proline.tolist() for _,x in df.groupby('cultivar')]; ns=[len(x) for x in g]; ms=[stats.tmean(x) for x in g]; vs=[stats.variance(x) for x in g]; w=[n/v for n,v in zip(ns,vs)]; W=sum(w); mw=sum(a*b for a,b in zip(w,ms))/W; k=len(g); f=sum(a*(b-mw)**2 for a,b in zip(w,ms))/(k-1); corr=1+2*(k-2)/(k*k-1)*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns)); f/=corr; print('classical',stats.f_oneway(*g)); print('Welch F,df1,df2,p',f,k-1,(k*k-1)/(3*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns))),stats.f.sf(f,k-1,(k*k-1)/(3*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns))))); print('BF',stats.levene(*g,center='median')); r=json.loads((b/'result.json').read_text()); c=r['canonical']; print('assumptions',c['assumptions']); print('uncertainty',c['uncertainty'])"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    import pandas as pd,json,pathlib,math; from scipy import stats; b=pathlib.Path('validation/trials/wine/output'); df=pd.read_csv(b/'cleaned.csv'); g=[x.proline.tolist() for _,x in df.groupby('cultivar')]; ns=[len(x) for x in g]; ms=[stats.tmean(x) for x in g]; vs=[stats.variance(x) for x in g]; w=[n/v for n,v in zip(ns,vs)]; W=sum(w); mw=sum(a*b for a,b in zip(w,ms))/W; k=len(g); f=sum(a*(b-mw)**2 for a,b in zip(w,ms))/(k-1); corr=1+2*(k-2)/(k*k-1)*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns)); f/=corr; print('classical',stats.f_oneway(*g)); print('Welch F,df1,df2,p',f,k-1,(k*k-1)/(3*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns))),stats.f.sf(f,k-1,(k*k-1)/(3*sum((1-a/W)**2/(n-1) for a,n in zip(w,ns))))); print('BF',stats.levene(*g,center='median')); r=json.loads((b/'result.json').read_text()); c=r['canonical']; print('assumptions',c['assumptions']); print('uncertainty',c['uncertainty'])
                                                                                                                                                                                                                                                                            ^^^^^^^^^^^^^^
AttributeError: module 'scipy.stats' has no attribute 'variance'. Did you mean: 'Covariance'?
> build 路 step-5
$ python -c "import pandas as pd,json,pathlib,math; from scipy import stats; b=pathlib.Path('validation/trials/wine/output'); df=pd.read_csv(b/'cleaned.csv'); g=[x.proline.tolist() for _,x in df.groupby('cultivar')]; ns=[len(x) for x in g]; ms=[pd.Series(x).mean() for x in g]; vs=[pd.Series(x).var() for x in g]; w=[n/v for n,v in zip(ns,vs)]; W=sum(w); mw=sum(a*b for a,b in zip(w,ms))/W; k=len(g); t=sum((1-a/W)**2/(n-1) for a,n in zip(w,ns)); f=sum(a*(b-mw)**2 for a,b in zip(w,ms))/(k-1)/(1+2*(k-2)/(k*k-1)*t); df2=(k*k-1)/(3*t); print('classical',stats.f_oneway(*g)); print('Welch F,df1,df2,p',f,k-1,df2,stats.f.sf(f,k-1,df2)); print('BF',stats.levene(*g,center='median')); r=json.loads((b/'result.json').read_text()); c=r['canonical']; print('assumptions',c['assumptions']); print('uncertainty',c['uncertainty'])"
classical F_onewayResult(statistic=np.float64(198.3503960598801), pvalue=np.float64(7.660612154900511e-45))
Welch F,df1,df2,p 149.81757387634497 2 108.8980004319174 5.432270729322019e-32
BF LeveneResult(statistic=np.float64(8.410154526902371), pvalue=np.float64(0.0003311073060936385))
assumptions {'normality': {'1': {'n': 59, 'method': 'Shapiro-Wilk', 'statistic': 0.9819, 'p_value': 0.5232, 'normal_at_alpha': True, 'skewness': 0.2238, 'note': None}, '2': {'n': 63, 'method': 'Shapiro-Wilk', 'statistic': 0.9281, 'p_value': 0.0012, 'normal_at_alpha': False, 'skewness': 0.9325, 'note': None}, '3': {'n': 48, 'method': 'Shapiro-Wilk', 'statistic': 0.9769, 'p_value': 0.4585, 'normal_at_alpha': True, 'skewness': 0.3091, 'note': None}}, 'variance': {'method': 'Brown-Forsythe (median-centred Levene)', 'statistic': 8.4102, 'p_value': 0.0003, 'equal_variance_at_alpha': False, 'note': None}, 'alpha': 0.05, 'normality_note': 'normality is a guide, not a gate; with n>=30 the CLT is invoked'}
uncertainty []
> build 路 step-5
$ python -c "import pandas as pd,pathlib; from scipy import stats;
for name,col in [('iris','petal_width'),('wine','proline')]:
 df=pd.read_csv(pathlib.Path('validation/trials')/name/'output/cleaned.csv'); gc='species' if name=='iris' else 'cultivar'; g=[x[col].tolist() for _,x in df.groupby(gc)]; k=len(g); n=sum(map(len,g)); grand=pd.Series(sum(g,[])).mean(); ssb=sum(len(x)*(pd.Series(x).mean()-grand)**2 for x in g); ssw=sum(((pd.Series(x)-pd.Series(x).mean())**2).sum() for x in g); sst=ssb+ssw; msw=ssw/(n-k); print(name,'eta2',ssb/sst,'reported_formula',(sst-msw*(k-1))/(sst+msw),'standard',(ssb-(k-1)*msw)/(sst+msw))"
iris eta2 0.928882930101213 reported_formula 0.998549333044129 standard 0.9274666522064421
wine eta2 0.7037435420801743 reported_formula 0.9946874521129346 standard 0.6989556197329594
> build 路 step-5
鈫?Write C:/Users/Kaihua/AppData/Local/Temp/opencode/stat_review_probes.py
Created file successfully: C:/Users/Kaihua/AppData/Local/Temp/opencode/stat_review_probes.py
> build 路 step-5
$ python C:\Users\Kaihua\AppData\Local\Temp\opencode\stat_review_probes.py
unknown_required {"new_required_field": null} echo= {'fields': ['new_required_field'], 'resolved': {}, 'unresolved': ['new_required_field'], 'missing_required': ['new_required_field'], 'schema_recognized': True} status= success
nested_object_required {"descriptive": {"groups": {}}} echo= {'fields': ['descriptive'], 'resolved': {'descriptive': 'descriptive'}, 'unresolved': [], 'missing_required': [], 'schema_recognized': True} status= success
array_item_type {"figures": [{"png": "figures/fig1.png"}]} echo= {'fields': ['figures'], 'resolved': {'figures': 'figures'}, 'unresolved': [], 'missing_required': [], 'schema_recognized': True} status= success
field_map_ignored {"new_required_field": null} echo= {'fields': ['new_required_field'], 'resolved': {}, 'unresolved': ['new_required_field'], 'missing_required': ['new_required_field'], 'schema_recognized': True} status= success
sample_size {"sample_size": null} echo= {'fields': ['sample_size'], 'resolved': {}, 'unresolved': ['sample_size'], 'missing_required': ['sample_size'], 'schema_recognized': True} status= success
nested_wrapper_description {"p_value": 0.2, "new_required_field": null} echo= {'fields': ['p_value', 'new_required_field'], 'resolved': {'p_value': 'p_value'}, 'unresolved': ['new_required_field'], 'missing_required': ['new_required_field'], 'schema_recognized': True} status= success
tcrit_scipy_df2= 4.302652729749462
mean_ci_[1,2,3]= {'level': 0.95, 'low': -0.4841, 'high': 4.4841, 'method': 't interval', 'df': 2}
missing_high normal exit= 0 [stats] status=partial fields_resolved=0 missing_required=[] 
  status= partial plan= {'kind': 'compare', 'group': 'g', 'value': 'v', 'value2': None, 'reason': "grouping variable 'g' with numeric response 'v'"} cleaning= {'rows_in': 8, 'rows_kept': 8, 'duplicate_rows_exact': 2, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [2, 3], 'missing_by_column': {'g': 0, 'v': 3}, 'missing_ratio_by_column': {'g': 0.0, 'v': 0.375}} tests= {'method': 'none', 'reason': 'at least one group has n<3; no inference performed (too few observations for a stable test)', 'statistic': None, 'p_value': None} ci= {} interp= {'text': 'Groups compared: a (n=1), b (n=4). Group means: a=1.0, b=3.5. No inferential test: at least one group has n<3; no inference performed (too few observations for a stable test). Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.', 'statistical_significance': 'not assessed', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['the measurement unit was not supplied in the data dictionary', 'multiple outcomes were not corrected for multiplicity']} uncertainty= ['2 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.', 'group(s) with n<3: a']
missing_high noscipy exit= 0 [stats] status=partial fields_resolved=0 missing_required=[] 
  status= partial plan= {'kind': 'compare', 'group': 'g', 'value': 'v', 'value2': None, 'reason': "grouping variable 'g' with numeric response 'v'"} cleaning= {'rows_in': 8, 'rows_kept': 8, 'duplicate_rows_exact': 2, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [2, 3], 'missing_by_column': {'g': 0, 'v': 3}, 'missing_ratio_by_column': {'g': 0.0, 'v': 0.375}} tests= {'method': 'none', 'reason': 'at least one group has n<3; no inference performed (too few observations for a stable test)', 'statistic': None, 'p_value': None} ci= {} interp= {'text': 'Groups compared: a (n=1), b (n=4). Group means: a=1.0, b=3.5. No inferential test: at least one group has n<3; no inference performed (too few observations for a stable test). Statistical significance is not the same as practical importance; the confidence interval gives the precision of the estimated difference.', 'statistical_significance': 'not assessed', 'practical_significance': 'compare the effect size and interval with the measurement resolution', 'caveats': ['the measurement unit was not supplied in the data dictionary', 'multiple outcomes were not corrected for multiplicity']} uncertainty= ['2 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.', 'group(s) with n<3: a']
paired normal exit= 0 [stats] status=partial fields_resolved=0 missing_required=[] 
  status= partial plan= {'kind': 'categorical', 'group': 'time', 'value': 'subject', 'value2': None, 'reason': 'two categorical variables'} cleaning= {'rows_in': 0, 'rows_kept': 0, 'duplicate_rows_exact': 0, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [], 'missing_by_column': {'time': 0, 'subject': 0}, 'missing_ratio_by_column': {'time': None, 'subject': None}} tests= {'method': 'none', 'p_value': None} ci= None interp= {'text': 'Categorical association not estimable.'} uncertainty= ["repeated readings averaged within experimental unit 'subject'; 0 independent units contribute to the test", 'fewer than two categories in one dimension; chi-square not computed']
paired noscipy exit= 0 [stats] status=partial fields_resolved=0 missing_required=[] 
  status= partial plan= {'kind': 'categorical', 'group': 'time', 'value': 'subject', 'value2': None, 'reason': 'two categorical variables'} cleaning= {'rows_in': 0, 'rows_kept': 0, 'duplicate_rows_exact': 0, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [], 'missing_by_column': {'time': 0, 'subject': 0}, 'missing_ratio_by_column': {'time': None, 'subject': None}} tests= {'method': 'none', 'p_value': None} ci= None interp= {'text': 'Categorical association not estimable.'} uncertainty= ["repeated readings averaged within experimental unit 'subject'; 0 independent units contribute to the test", 'fewer than two categories in one dimension; chi-square not computed']
tmp= C:\Users\Kaihua\AppData\Local\Temp\opencode\stats-review-pj37ofrt
> build 路 step-5
$ python -c "import sys,json,pathlib,tempfile,subprocess,os; sys.path.insert(0,'submission/scripts'); import stat_analysis as sa; print('normal mean CI',sa.mean_ci([1,2,3])); sa._st=None; print('no-scipy mean CI',sa.mean_ci([1,2,3])); print('no-scipy diff CI',sa.mean_difference_ci([1,2,3],[4,5,6]));
try: print(sa.mannwhitney([100,101,102],[1,2,4]))
except Exception as e: print('no-scipy rank error',type(e).__name__,str(e))
root=pathlib.Path.cwd(); t=pathlib.Path(tempfile.mkdtemp(prefix='stats-review2-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); rows='g,v\na,1\na,2\na,3\na,NA\na,NA\na,NA\na,NA\nb,4\nb,5\nb,6\nb,NA\nb,NA\nb,NA\nb,NA\n'; (t/'d.csv').write_text(rows); (t/'case.json').write_text(json.dumps({'case_id':'m','data':{'path':'d.csv'},'group_column':'g','value_column':'v'})); p=subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(t/'case.json'),'--out',str(t/'o'),'--work',str(t/'o')],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True,text=True); r=json.loads((t/'o/result.json').read_text()); print('high missing',p.stdout.strip(),r['status'],r['canonical']['cleaning'],r['canonical']['uncertainty'])"
normal mean CI {'level': 0.95, 'low': -0.4841, 'high': 4.4841, 'method': 't interval', 'df': 2}
no-scipy mean CI {'level': 0.95, 'low': 0.8684, 'high': 3.1316, 'method': 't interval', 'df': 2}
no-scipy diff CI {'level': 0.95, 'estimate': -3.0, 'low': -4.6003, 'high': -1.3997, 'se': 0.8165, 'df': 4.0, 'method': 'Welch mean difference'}
no-scipy rank error AttributeError 'NoneType' object has no attribute 'mannwhitneyu'
high missing [stats] status=success fields_resolved=0 missing_required=[] success {'rows_in': 14, 'rows_kept': 14, 'duplicate_rows_exact': 6, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [4, 5, 6, 11, 12, 13], 'missing_by_column': {'g': 0, 'v': 8}, 'missing_ratio_by_column': {'g': 0.0, 'v': 0.5714285714285714}} ['6 exact duplicate row(s) present; retained in the analysis unit and reported, not silently dropped.', "more than 50% of 'v' values are missing; estimates are unstable"]
> build 路 step-5
$ python -c "import sys,json,pathlib,tempfile,subprocess,os,sqlite3; sys.path.insert(0,'submission/scripts'); import stat_io as sio,stat_analysis as sa; t=sio.Table(['g','v'],[['a',1],['a',1]]); print(sa.clean_table(t,{'na'},dedup_keys=['does_not_exist'])); root=pathlib.Path.cwd(); d=pathlib.Path(tempfile.mkdtemp(prefix='stats-sql-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); con=sqlite3.connect(d/'x.db'); con.execute('create table t(g text,v real)'); con.commit(); con.close();
for name,spec in [('badquery',{'query':'SELECT * FROM nope'}),('badtable',{'table':'nope'})]:
 (d/'case.json').write_text(json.dumps({'case_id':name,'data':{'path':'x.db',**spec}})); p=subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(d/name),'--work',str(d/name)],capture_output=True,text=True); r=json.loads((d/name/'result.json').read_text()); print(name,p.returncode,p.stdout.strip(),r['status'],r['errors'])"
([['a', 1], ['a', 1]], {'rows_in': 2, 'rows_kept': 2, 'duplicate_rows_exact': 1, 'duplicate_rule': 'keyed dedup on does_not_exist', 'duplicate_row_indexes': [1], 'missing_by_column': {'g': 0, 'v': 0}, 'missing_ratio_by_column': {'g': 0.0, 'v': 0.0}})
badquery 0 [stats] failed: analysis failed: no such table: nope failed [{'type': 'input_error', 'reason': 'analysis failed: no such table: nope', 'detail': ''}]
badtable 0 [stats] failed: analysis failed: no such table: nope failed [{'type': 'input_error', 'reason': 'analysis failed: no such table: nope', 'detail': ''}]
> build 路 step-5
$ python -c "import json,pathlib; p=pathlib.Path('submission/examples'); print((p/'demo_case.json').read_text()); print((p/'demo_data.csv').read_text()[:500])"
{
  "case_id": "synthetic-demo",
  "task": "Compare the response value across the three treatment groups. Report descriptive statistics, an assumption-checked test, the effect size and a 95% confidence interval, and a plain interpretation. Flag missing values, outliers and duplicate rows.",
  "data": {"path": "demo_data.csv"},
  "data_dictionary": {
    "treatment": {"label": "Treatment", "type": "string", "role": "group"},
    "response": {"label": "Response", "unit": "mg/L", "type": "numeric"}
  },
  "group_column": "treatment",
  "value_column": "response",
  "output_contract": {
    "schema": {
      "type": "object",
      "properties": {
        "case_id": {"type": "string"},
        "status": {"type": "string"},
        "descriptive_statistics": {"type": "object"},
        "test_results": {"type": "object"},
        "effect_size": {"type": "object"},
        "confidence_intervals": {"type": "object"},
        "assumptions": {"type": "object"},
        "interpretation": {"type": "string", "minLength": 40},
        "cleaned_table": {"type": "string", "format": "csv"},
        "code": {"type": "string", "format": "py"},
        "sources": {"type": "array", "minItems": 1},
        "uncertainty": {"type": "array", "minItems": 1},
        "anomalies": {"type": "array"},
        "change_log": {"type": "array", "minItems": 1}
      },
      "required": [
        "case_id", "status", "descriptive_statistics", "test_results",
        "effect_size", "confidence_intervals", "assumptions", "interpretation",
        "cleaned_table", "code", "sources", "uncertainty", "anomalies", "change_log"
      ]
    }
  }
}

treatment,response,batch
Control,11.8,B1
Control,12.4,B1
Control,11.1,B2
Control,12.9,B2
Control,11.6,B3
Control,12.0,B3
Low dose,9.7,B1
Low dose,10.3,B1
Low dose,9.1,B2
Low dose,10.8,B2
Low dose,9.9,B3
Low dose,10.2,B3
High dose,8.4,B1
High dose,7.9,B1
High dose,8.8,B2
High dose,8.1,B2
High dose,9.0,B3
High dose,7.6,B3
High dose,7.9,B3
Control,11.1,B2
Control,NA,B3
Low dose,10.3,B1
> build 路 step-5
$ python -c "import pathlib,subprocess,sys,json; b=pathlib.Path('validation/trials');
for d in sorted(b.iterdir()):
 p=subprocess.run([sys.executable,'submission/scripts/check_result.py','--result',str(d/'output/result.json'),'--out',str(d/'output')],capture_output=True,text=True); print(d.name,p.returncode,p.stdout.strip().replace('\n',' | '))"
concrete 0 [check] PASS: 15/15 checks passed
edge 0 [check] PASS: 19/19 checks passed
iris 0 [check] PASS: 19/19 checks passed
readings 0 [check] PASS: 15/15 checks passed
wine 0 [check] PASS: 19/19 checks passed
> build 路 step-5
$ python -c "import pathlib,tempfile,subprocess,sys,json,os; root=pathlib.Path.cwd(); d=pathlib.Path(tempfile.mkdtemp(prefix='stats-corr-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); (d/'d.csv').write_text('x,y\n1,2\n2,4\n3,5\n4,7\n5,8\n'); (d/'case.json').write_text(json.dumps({'case_id':'corr','data':{'path':'d.csv'},'value_column':'x'})); out=d/'o'; p=subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(out),'--work',str(out)],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True,text=True); print(p.stdout.strip()); q=subprocess.run([sys.executable,'submission/scripts/check_result.py','--result',str(out/'result.json'),'--out',str(out)],capture_output=True,text=True); print('check exit',q.returncode,q.stdout.strip()); print('dir',d)"
[stats] status=partial fields_resolved=0 missing_required=[]
check exit 0 [check] PASS: 24/24 checks passed
dir C:\Users\Kaihua\AppData\Local\Temp\opencode\stats-corr-bmkudflz
> build 路 step-5
$ python -c "import json,pathlib; d=pathlib.Path(r'C:\Users\Kaihua\AppData\Local\Temp\opencode\stats-corr-bmkudflz'); r=json.loads((d/'o/result.json').read_text()); print(r['canonical']['plan']); print(r['canonical']['descriptive']); print(r['canonical']['tests']); print(json.loads((d/'o/independent-check.json').read_text()))"
{'kind': 'compare', 'group': 'x', 'value': 'x', 'value2': None, 'reason': "grouping variable 'x' with numeric response 'x'"}
{'value': 'x', 'label': 'x', 'unit': None, 'groups': {'1': {'n': 1, 'mean': 1.0, 'sd': None, 'median': 1.0, 'q1': 1.0, 'q3': 1.0, 'min': 1.0, 'max': 1.0, 'skewness': None, 'kurtosis_excess': None, 'iqr': 0.0, 'sem': None, 'mean_ci95': None}, '2': {'n': 1, 'mean': 2.0, 'sd': None, 'median': 2.0, 'q1': 2.0, 'q3': 2.0, 'min': 2.0, 'max': 2.0, 'skewness': None, 'kurtosis_excess': None, 'iqr': 0.0, 'sem': None, 'mean_ci95': None}, '3': {'n': 1, 'mean': 3.0, 'sd': None, 'median': 3.0, 'q1': 3.0, 'q3': 3.0, 'min': 3.0, 'max': 3.0, 'skewness': None, 'kurtosis_excess': None, 'iqr': 0.0, 'sem': None, 'mean_ci95': None}, '4': {'n': 1, 'mean': 4.0, 'sd': None, 'median': 4.0, 'q1': 4.0, 'q3': 4.0, 'min': 4.0, 'max': 4.0, 'skewness': None, 'kurtosis_excess': None, 'iqr': 0.0, 'sem': None, 'mean_ci95': None}, '5': {'n': 1, 'mean': 5.0, 'sd': None, 'median': 5.0, 'q1': 5.0, 'q3': 5.0, 'min': 5.0, 'max': 5.0, 'skewness': None, 'kurtosis_excess': None, 'iqr': 0.0, 'sem': None, 'mean_ci95': None}}, 'dropped_missing_rows': 0}
{'method': 'none', 'reason': 'at least one group has n<3; no inference performed (too few observations for a stable test)', 'statistic': None, 'p_value': None}
{'failures': 0, 'total_checks': 24, 'checks': [{'check': 'result_has_case_id', 'ok': True, 'detail': 'case_id=corr'}, {'check': 'no_missing_required', 'ok': True, 'detail': 'missing=[]'}, {'check': 'n_matches_1', 'ok': True, 'detail': 'report=1 recomputed=1'}, {'check': 'mean_matches_1', 'ok': True, 'detail': 'report=1.0 recomputed=1.0'}, {'check': 'sd_matches_1', 'ok': True, 'detail': 'report=None recomputed=None'}, {'check': 'median_matches_1', 'ok': True, 'detail': 'report=1.0 recomputed=1.0'}, {'check': 'n_matches_2', 'ok': True, 'detail': 'report=1 recomputed=1'}, {'check': 'mean_matches_2', 'ok': True, 'detail': 'report=2.0 recomputed=2.0'}, {'check': 'sd_matches_2', 'ok': True, 'detail': 'report=None recomputed=None'}, {'check': 'median_matches_2', 'ok': True, 'detail': 'report=2.0 recomputed=2.0'}, {'check': 'n_matches_3', 'ok': True, 'detail': 'report=1 recomputed=1'}, {'check': 'mean_matches_3', 'ok': True, 'detail': 'report=3.0 recomputed=3.0'}, {'check': 'sd_matches_3', 'ok': True, 'detail': 'report=None recomputed=None'}, {'check': 'median_matches_3', 'ok': True, 'detail': 'report=3.0 recomputed=3.0'}, {'check': 'n_matches_4', 'ok': True, 'detail': 'report=1 recomputed=1'}, {'check': 'mean_matches_4', 'ok': True, 'detail': 'report=4.0 recomputed=4.0'}, {'check': 'sd_matches_4', 'ok': True, 'detail': 'report=None recomputed=None'}, {'check': 'median_matches_4', 'ok': True, 'detail': 'report=4.0 recomputed=4.0'}, {'check': 'n_matches_5', 'ok': True, 'detail': 'report=1 recomputed=1'}, {'check': 'mean_matches_5', 'ok': True, 'detail': 'report=5.0 recomputed=5.0'}, {'check': 'sd_matches_5', 'ok': True, 'detail': 'report=None recomputed=None'}, {'check': 'median_matches_5', 'ok': True, 'detail': 'report=5.0 recomputed=5.0'}, {'check': 'p_value_in_range', 'ok': True, 'detail': 'p=None'}, {'check': 'statistic_finite', 'ok': True, 'detail': 'statistic=None'}]}
> build 路 step-5
$ python -c "import pathlib,tempfile,subprocess,sys,json,os; root=pathlib.Path.cwd(); d=pathlib.Path(tempfile.mkdtemp(prefix='stats-const-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); (d/'d.csv').write_text(''.join(f'{i},{i}\n' for i in range(1,21))); (d/'task.md').write_text('correlation between x and y'); (d/'case.json').write_text(json.dumps({'case_id':'const','data':{'path':'d.csv'}})); p=subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(d/'o'),'--work',str(d/'o')],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True,text=True); r=json.loads((d/'o/result.json').read_text()); print(p.stdout.strip(),r['status'],r['canonical']['plan'],r['canonical']['tests'],r['canonical']['interpretation'],r['canonical'].get('anomalies'))"
[stats] status=success fields_resolved=0 missing_required=[] success {'kind': 'correlation', 'group': None, 'value': '1', 'value2': '1', 'reason': 'task asks about an association between two numeric variables'} {'method': 'Pearson correlation', 'statistic': 1.0, 'p_value': 0.0, 'alternative': 'two-sided (association != 0)'} {'text': 'Association between 1 and 1: Pearson correlation statistic=1.0, p=0.0. An association is not causation; observational pairs carry unmeasured confounding.', 'statistical_significance': 'not significant at alpha=0.05', 'caveats': ['correlation does not imply causation', 'a confidence interval describes the estimate, not individual values']} []
> build 路 step-5
$ python -c "import pathlib,tempfile,subprocess,sys,json,os; root=pathlib.Path.cwd(); d=pathlib.Path(tempfile.mkdtemp(prefix='stats-const2-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); (d/'d.csv').write_text('x,y\n'+''.join(f'{i},{i}\n' for i in range(1,21))); (d/'task.md').write_text('correlation between x and y'); (d/'case.json').write_text(json.dumps({'case_id':'const','data':{'path':'d.csv'}})); p=subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(d/'o'),'--work',str(d/'o')],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True,text=True); r=json.loads((d/'o/result.json').read_text()); print(p.stdout.strip(),r['status'],r['canonical']['plan'],r['canonical']['tests'],r['canonical']['association'],r['canonical']['interpretation'])"
[stats] status=success fields_resolved=0 missing_required=[] success {'kind': 'correlation', 'group': None, 'value': 'x', 'value2': 'y', 'reason': 'task asks about an association between two numeric variables'} {'method': 'Pearson correlation', 'statistic': 1.0, 'p_value': 0.0, 'alternative': 'two-sided (association != 0)'} {'n': 20, 'pearson': {'r': 1.0, 'p_value': 0.0, 'ci95': {'level': 0.95, 'low': 1.0, 'high': 1.0, 'method': 'Fisher z'}, 'magnitude': 'large'}, 'spearman': {'rho': 1.0, 'p_value': 0.0, 'magnitude': 'large'}} {'text': 'Association between x and y: Pearson correlation statistic=1.0, p=0.0. An association is not causation; observational pairs carry unmeasured confounding.', 'statistical_significance': 'not significant at alpha=0.05', 'caveats': ['correlation does not imply causation', 'a confidence interval describes the estimate, not individual values']}
> build 路 step-5
$ python -c "import sys; sys.path.insert(0,'submission/scripts'); import stat_analysis as s; print(s.pearson_spearman([1]*20,list(range(20))))"
D:\CALL\Desktop\Supervisor\锟皆硷拷\锟斤拷锟斤拷\锟斤拷锟斤拷锟斤拷锟斤拷\12锟铰诧拷品锟斤拷战锟斤拷\统锟狡凤拷锟斤拷锟斤拷锟斤拷锟斤拷锟絓submission/scripts\stat_analysis.py:485: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
  pr, pp = _st.pearsonr(xs, ys)
D:\CALL\Desktop\Supervisor\锟皆硷拷\锟斤拷锟斤拷\锟斤拷锟斤拷锟斤拷锟斤拷\12锟铰诧拷品锟斤拷战锟斤拷\统锟狡凤拷锟斤拷锟斤拷锟斤拷锟斤拷锟絓submission/scripts\stat_analysis.py:486: ConstantInputWarning: An input array is constant; the correlation coefficient is not defined.
  sr, sp = _st.spearmanr(xs, ys)
{'n': 20, 'pearson': {'r': None, 'p_value': None, 'ci95': {'level': 0.95, 'low': None, 'high': None, 'method': 'Fisher z'}, 'magnitude': 'large'}, 'spearman': {'rho': None, 'p_value': None, 'magnitude': 'large'}}
> build 路 step-5
鏈€灏忓弽渚嬭繕纭浜嗘洿涓ラ噸鐨勮璁¤矾鐢遍敊璇細鍙湁 5 瀵硅繛缁暟鎹椂锛宍x` 浼氳鍚屾椂褰撴垚鍒嗙粍鍙橀噺鍜屾暟鍊煎彉閲忥紝杈撳嚭鈥滄寜 x 姣旇緝 x鈥濊€岄潪鐩稿叧鍒嗘瀽锛屼笖鑷浠?PASS銆傚彟澶栵紝鏃?scipy 鏃剁▼搴忔妸 t 涓寸晫鍊兼崲鎴愭鎬佷复鐣屽€硷紝鍗翠粛鏍囨敞涓?t 鍖洪棿銆?
$ Remove-Item -LiteralPath 'validation/trials/readings/a','validation/trials/readings/b','validation/trials/readings/c','validation/trials/readings/d' -Recurse -Force
(no output, exit code 0)
> build 路 step-5
$ python -c "import sys,json; sys.path.insert(0,'submission/scripts'); import contract; c={'output_contract':{'fields':{'description':'declared outputs','p_value':{'type':'number'},'brand_new_required':{'type':'string'}}}}; print(contract.fields_of(c['output_contract'])); print(contract.resolve_result(c,{'case_id':'x','status':'success','tests':{'p_value':.2}})['output_contract_echo'])"
{'fields': {'required': True, 'description': 'declared outputs', 'p_value': {'type': 'number'}, 'brand_new_required': {'type': 'string'}}}
{'fields': ['fields'], 'resolved': {}, 'unresolved': ['fields'], 'missing_required': ['fields'], 'schema_recognized': True}
> build 路 step-5
$ python -c "import pathlib,tempfile,subprocess,sys,json,os; d=pathlib.Path(tempfile.mkdtemp(prefix='stats-const3-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); (d/'d.csv').write_text('x,y\n'+''.join(f'1,{i}\n' for i in range(1,21))); (d/'task.md').write_text('correlation between x and y'); (d/'case.json').write_text(json.dumps({'case_id':'const','data':{'path':'d.csv'}})); subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(d/'o'),'--work',str(d/'o')],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True); r=json.loads((d/'o/result.json').read_text()); print(r['status'],r['canonical']['tests'],r['canonical']['effect_sizes'],r['canonical']['interpretation'])"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    import pathlib,tempfile,subprocess,sys,json,os; d=pathlib.Path(tempfile.mkdtemp(prefix='stats-const3-',dir=r'C:\Users\Kaihua\AppData\Local\Temp\opencode')); (d/'d.csv').write_text('x,y\n'+''.join(f'1,{i}\n' for i in range(1,21))); (d/'task.md').write_text('correlation between x and y'); (d/'case.json').write_text(json.dumps({'case_id':'const','data':{'path':'d.csv'}})); subprocess.run([sys.executable,'submission/scripts/stat_case.py','--case',str(d/'case.json'),'--out',str(d/'o'),'--work',str(d/'o')],env={**os.environ,'STATS_SKIP_FIG':'1'},capture_output=True); r=json.loads((d/'o/result.json').read_text()); print(r['status'],r['canonical']['tests'],r['canonical']['effect_sizes'],r['canonical']['interpretation'])
                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             ~~~~~~~~~~~~~~^^^^^^^^^
KeyError: 'tests'
> build 路 step-5
$ python -c "import pathlib,json; ds=sorted(pathlib.Path(r'C:\Users\Kaihua\AppData\Local\Temp\opencode').glob('stats-const3-*')); d=ds[-1]; print(json.loads((d/'o/result.json').read_text()))"
{'case_id': 'const', 'status': 'success', 'canonical': {'case_id': 'const', 'status': 'success', 'data_dictionary': {}, 'sources': [{'path': 'C:\\Users\\Kaihua\\AppData\\Local\\Temp\\opencode\\stats-const3-irpeir6s\\d.csv', 'role': 'primary', 'sha256': '56b616a5162a107b0049fc45f20459d996f9e9f55f04d9d3ac643d65940d9334', 'rows': 20, 'columns': ['x', 'y'], 'query': None, 'table': 'd', 'kind': 'file'}], 'anomalies': [], 'uncertainty': ['a single variable is described; no between-group inference is possible'], 'change_records': [], 'quality_checks': {'p_value_in_range': True, 'descriptive_present': True, 'effect_size_present': False, 'ci_present': True, 'no_silent_deletion': True, 'figures': []}, 'figures': [], 'notes': [], 'plan': {'kind': 'describe', 'group': None, 'value': 'y', 'value2': None, 'reason': 'single numeric variable; descriptive analysis only'}, 'data_profile': {'n_rows': 20, 'columns': {'x': {'kind': 'numeric_or_category', 'missing': 0, 'distinct': 1, 'values': ['1']}, 'y': {'kind': 'numeric', 'missing': 0, 'distinct': 20}}}, 'cleaning': {'rows_in': 20, 'rows_kept': 20, 'duplicate_rows_exact': 0, 'duplicate_rule': 'exact duplicate rows counted and retained (not dropped)', 'duplicate_row_indexes': [], 'missing_by_column': {'y': 0}, 'missing_ratio_by_column': {'y': 0.0}}, 'missing_values': {'y': 0}, 'duplicates': {'exact_duplicate_rows': 0, 'rule': 'exact duplicate rows counted and retained (not dropped)'}, 'outliers': {'method': 'Tukey 1.5xIQR', 'by_group': {'__all__': {'n': 20, 'flagged': 0, 'values': []}}, 'total_flagged': 0}, 'retained_n': 20, 'descriptive': {'value': 'y', 'unit': None, 'summary': {'n': 20, 'mean': 10.5, 'sd': 5.9161, 'median': 10.5, 'q1': 5.75, 'q3': 15.25, 'min': 1.0, 'max': 20.0, 'skewness': 0.0, 'kurtosis_excess': -1.206, 'iqr': 9.5, 'sem': 1.3229}, 'mean_ci95': {'level': 0.95, 'low': 7.7312, 'high': 13.2688, 'method': 't interval', 'df': 19}}, 'assumptions': {'normality': {'n': 20, 'method': 'Shapiro-Wilk', 'statistic': 0.9604, 'p_value': 0.5514, 'normal_at_alpha': True, 'skewness': 0.0, 'note': None}}, 'confidence_intervals': {'group_mean_ci95': {'__all__': {'level': 0.95, 'low': 7.7312, 'high': 13.2688, 'method': 't interval', 'df': 19}}}, 'interpretation': {'text': 'Descriptive summary of y: n=20, mean=10.5, SD=5.9161, median=10.5 (Q1-Q3 5.75-15.25). 0 value(s) flagged by the 1.5xIQR rule; flagged values are reported, not removed.', 'statistical_significance': 'not applicable (descriptive analysis)', 'caveats': ['no test is reported because no group or association was requested']}, 'chart': {'choice': 'histogram with mean marker', 'rationale': 'single continuous variable: show its distribution'}, 'report': '# Statistical analysis report - const\n\n**Design:** single numeric variable; descriptive analysis only\n\n## Interpretation\n\nDescriptive summary of y: n=20, mean=10.5, SD=5.9161, median=10.5 (Q1-Q3 5.75-15.25). 0 value(s) flagged by the 1.5xIQR rule; flagged values are reported, not removed.\n\nCaveats: no test is reported because no group or association was requested', 'cleaned_table': 'cleaned.csv', 'code_path': 'code/stat_case.py', 'input_manifest': [{'path': 'C:\\Users\\Kaihua\\AppData\\Local\\Temp\\opencode\\stats-const3-irpeir6s\\d.csv', 'role': 'primary', 'sha256': '56b616a5162a107b0049fc45f20459d996f9e9f55f04d9d3ac643d65940d9334', 'rows': 20, 'columns': ['x', 'y'], 'query': None, 'table': 'd', 'kind': 'file'}]}, 'output_contract_echo': {'fields': [], 'resolved': {}, 'unresolved': [], 'missing_required': [], 'schema_recognized': True}}
> build 路 step-5
## 瀹℃煡鑼冨洿涓庡熀绾?
宸插疄闄呰繍琛岋細

- `python validation/verify_stats.py`锛? 涓渚嬪潎 `OK`锛宍total mismatches: 0`銆?- `python validation/robustness.py`锛? 涓紓甯哥敤渚嬪潎閫氳繃銆?- 瀵?5 涓幇鏈夎緭鍑洪€愪釜杩愯 `check_result.py`锛氬潎 `PASS`銆?- 鍙﹀鏋勯€犱簡璁捐璇嗗埆銆佸绾︽牎楠屻€佹棤 scipy銆侀噸澶嶈繍琛屻€侀珮缂哄け鐜囥€丼QLite 澶辫触绛夋渶灏忓弽渚嬨€?
**杩欎簺鍏ㄧ豢缁撴灉涓嶈冻浠ヨ瘉鏄庨鐗堟纭€?* 鐜版湁閲戞爣鍑嗗彧澶嶆牳鍒嗙粍鍧囧€煎拰涓绘楠岀粺璁￠噺锛屾病鏈夊鏍?蠅虏銆佺疆淇″尯闂淬€佸绾﹀祵濂楃被鍨嬨€佹竻娲楁祦姘存垨鍥句欢纭畾鎬с€?
---

## 1. 缁熻姝ｇ‘鎬?
### 1.1 蠅虏 鍏紡閿欒锛岀湡瀹炴渚嬪凡绠楀嚭涓嶅彲鑳藉ぇ浜?1 鐨勬晥搴旈噺

**浣嶇疆锛?* `submission/scripts/stat_analysis.py:410-422`锛宍omega_squared()`銆?
褰撳墠鍏紡涓猴細

```python
(ss_total - ms_within * (k - 1)) / (ss_total + ms_within)
```

鍒嗗瓙鍑忓幓浜嗙粍闂存牎姝ｉ」锛屽垎姣嶅嵈鍙姞涓€娆?`MS_within`锛岄噺绾蹭笉涓€鑷淬€?
姝ｇ‘鐨勪竴鍥犵礌 蠅虏 搴斾负锛?
```python
(ss_between - (k - 1) * ms_within) / (ss_total + ms_within)
```

**鐪熷疄杈撳嚭璇佹嵁锛?*

| 妗堜緥 | 鎶ュ憡 蠅虏 | 鐢ㄧ浉鍚?`cleaned.csv` 閲嶇畻鐨勬爣鍑?蠅虏 |
|---|---:|---:|
| `iris` | **0.9985** | **0.9275** |
| `wine` | **0.9947** | **0.6990** |

`iris` 鐨?畏虏=0.9289锛屜壜?鍗磋揪鍒?0.9985锛沗wine` 鐨?畏虏=0.7037锛屜壜?杈惧埌 0.9947銆備簩鑰呴兘涓嶆槸鑸嶅叆璇樊銆?
**褰卞搷锛?* 鏁堝簲閲忚鏄庢樉楂樹及锛屼笖杩濆弽 蠅虏 鐨勫彇鍊煎惈涔夈€俙verify_stats.py:53-72` 鍙鏌?F 鍜?p锛屽洜姝ゆ病鏈夊彂鐜般€?
---

### 1.2 灏忔牱鏈繛缁彉閲忚璇瘑鍒垚鍒嗙粍鍙橀噺锛屽彲瀹屽叏绠楅敊鍒嗘瀽绫诲瀷

**浣嶇疆锛?*

- `submission/scripts/stat_io.py:399-403`锛氭暟鍊煎垪涓嶈秴杩?12 涓笉鍚屽€兼椂褰掍负 `numeric_or_category`銆?- `stat_io.py:406-412`锛歚numeric_columns()` 鍙帴鍙?`numeric`锛屾帓闄?`numeric_or_category`銆?- `submission/scripts/stat_case.py:71-95`锛歚numeric_or_category` 鍙互杩涘叆鍒嗙粍鍒楋紝鑰屾暟鍊煎垪鍒楄〃姝ゆ椂鍙兘涓虹┖銆?- `stat_case.py:78-89`锛氶殢鍚庨敊璇繘鍏?compare 鎴?categorical 鍒嗘敮銆?
**鏈€灏忓鐜帮細**

`data.csv`锛?
```csv
x,y
1,2
2,4
3,5
4,7
5,8
```

`task.md` 鍐?`correlation between x and y`锛屼笉鎸囧畾鍒嗙粍鍒椼€?
瀹為檯杈撳嚭涓猴細

```json
{
  "kind": "compare",
  "group": "x",
  "value": "x",
  "reason": "grouping variable 'x' with numeric response 'x'"
}
```

鍗崇▼搴忔寜姣忎釜 x 鍊煎垎缁勶紝鍐嶁€滄瘮杈?x 涓?x鈥濓紝姣忕粍 n=1锛屾渶缁堜笉缁欑浉鍏冲垎鏋愩€?*鑷浠?PASS**锛屽洜涓哄畠鍙獙璇佽繖浜涢敊璇垎缁勬弿杩拌兘鍚︿粠琛ㄩ噷閲嶇畻銆?
閰嶅鏁版嵁涔熶細鍙楁崯銆備緥濡傦細

```csv
subject,time,value
s1,pre,1
s1,post,2
s2,pre,2
s2,post,3
s3,pre,3
s3,post,5
```

澹版槑 `subject` 涓哄疄楠屽崟鍏冦€乣time` 涓哄垎缁勩€乣value` 涓烘暟鍊煎悗锛岀▼搴忓厛璇嗗埆涓?categorical锛屽啀鎶?subject 鍚勬椂闂寸偣鐨勬暟鍊煎钩鍧囨帀锛岃緭鍑猴細

```text
repeated readings averaged within experimental unit 'subject';
0 independent units contribute to the test
```

杩欎笉鏄厤瀵瑰垎鏋愶紱`analyse()` 涓篃娌℃湁閰嶅妫€楠岃矾寰勩€傚嵆浣挎暟鍊煎垪涓嶅悓鍊艰緝澶氾紝`aggregate_units()` 浠嶄細鎶婂悓涓€ subject 鐨?pre/post 鍚堝苟锛岃€屼笉鏄繚鐣欓厤瀵圭粨鏋勩€?
---

### 1.3 p 鍊煎厛鑸嶅叆鎴?0锛屽啀鏍规嵁 0 鍒ゅ畾鈥滀笉鏄捐憲鈥?
**浣嶇疆锛?*

- `stat_analysis.py:117-124`锛氶粯璁や繚鐣?4 浣嶅皬鏁般€?- `stat_case.py:636-640`锛歝ompare 鏂囨湰鍒ゆ柇銆?- `stat_case.py:532-535`銆乣579-580`銆乣656-658`锛氱浉鍏炽€佸垎绫诲拰缁撴瀯鍖?significance 鍒ゆ柇銆?- 澶氬浣跨敤 `(p or 1) < ALPHA`锛宲=0.0 浼氳褰撴垚鍋囧€笺€?
**鐪熷疄杈撳嚭锛?*

- `concrete`锛氭枃鏈?`p=0.0`锛屽悓娈电О鈥渟tatistically significant鈥濓紱浣? 
  `interpretation.statistical_significance = "not significant at alpha=0.05"`銆?- `iris`銆乣wine`锛氬悓鏍峰嚭鐜版枃鏈樉钁椼€佺粨鏋勫寲瀛楁涓嶆樉钁楃殑鐭涚浘銆?- `wine` 鐨?scipy 鍘熷 p 绾︿负 `7.66e-45`锛屼笉鏄笉鏄捐憲銆?
鐩稿叧鍒嗘敮鍚屾牱鍙楀奖鍝嶏細瀹屽叏绾挎€х浉鍏崇殑 20 瀵规暟鎹緭鍑?`p=0.0`锛屽嵈鏍囪涓?`not significant`銆?
**寤鸿锛?* 鐢ㄦ湭鑸嶅叆 p 鍋氭墍鏈夊垽鏂紱灞曠ず鏃朵娇鐢ㄧ瀛﹁鏁版硶鎴栨槑纭啓 `<0.0001`锛屼笉瑕佹妸鏈垗鍏ュ€兼浛鎹㈡垚 0銆?
---

### 1.4 鏂瑰樊榻愭€ф鏌ョ粨鏋滆璁＄畻锛屼絾娌℃湁鍙備笌澶氱粍妫€楠岄€夋嫨

**浣嶇疆锛?* `stat_case.py:430-472`銆?
`equal_var` 鍦ㄧ 434 琛岃祴鍊硷紝浣嗗悗缁病鏈変娇鐢ㄣ€備袱缁勪娇鐢?Welch 鏄悎鐞嗙殑锛涗笁缁勫強浠ヤ笂鍙 `normal_ok and not zero_var`锛屽氨鐩存帴浣跨敤鏅€?ANOVA銆?
**鐪熷疄鍙嶄緥锛歚wine`**

- Brown鈥揊orsythe锛歚p=0.0003`锛宍equal_variance_at_alpha=false`銆?- 浠嶉€夋嫨鏅€?ANOVA锛歚F=198.3504`銆?- 鐢ㄥ悓涓€鏁版嵁璁＄畻 Welch ANOVA锛歚F鈮?49.8176`锛宍df2鈮?08.898`锛宍p鈮?.43e-32`銆?- 杈撳嚭 `status="success"`锛宍uncertainty=[]`锛屾病鏈夊紓鏂瑰樊璀﹀憡銆?
鏅€?ANOVA 骞堕潪浠讳綍鎯呭喌涓嬮兘缁濆涓嶈兘鎶ワ紝浣嗚繖閲屼笌鈥滃亣璁炬鏌ュ悗鏀规崲妫€楠屸€濈殑鎵胯涓嶄竴鑷达紝涔熸病鏈夋槑纭彁绀哄叾鐙珛缁勩€佺瓑鏂瑰樊鍓嶆彁宸茶鎷掔粷銆?
---

### 1.5 鏁堝簲閲忎笌鍖洪棿杩樻湁涓ゅ鍙ｅ緞缂哄彛

**Spearman 琚€変负涓诲垎鏋愭椂娌℃湁缃俊鍖洪棿銆?*

- `stat_analysis.py:492-493`锛歋pearman 鍙湁 蟻 鍜?p锛屾病鏈?CI銆?- `stat_case.py:513-521`锛氫富鍒嗘瀽涓?Spearman 鏃朵粛鍙?`primary.get("ci95")`锛屽緱鍒?`None`銆?- 浣?`confidence_intervals` 浠嶅嚭鐜?`"correlation_ci95": null`銆?
渚嬪 `x=[1,1,1,1,100]`銆乣y=[1,2,3,4,5]` 浼氬洜鍋忓害閫夋嫨 Spearman锛屽嵈娌℃湁鎵€鎵胯鐨勫叧閿及璁?95% CI銆?
**鏃?scipy 鐨?t 鍖洪棿涓嶆槸 t 鍖洪棿銆?*

- `stat_analysis.py:302-309`锛歚_t_ppf()` 鍦ㄦ病鏈?scipy 鏃舵棤鏉′欢杩斿洖姝ｆ€佷复鐣屽€硷紝鍗充娇 `df=2`銆?- `mean_ci()` 浠嶆爣娉?`method="t interval"`銆?
`mean_ci([1,2,3])`锛?
```text
鏈?scipy锛歔-0.4841, 4.4841]   # t(2) 涓寸晫鍊?4.30265
鏃?scipy锛歔 0.8684, 3.1316]   # 姝ｆ€佷复鐣屽€?1.95996
```

鍚庤€呮槑鏄捐繃绐勩€傛棤 scipy 鏃惰嫢杩涘叆绉╂楠屽垎鏀紝`mannwhitney()` 杩樹細鍥?`_st is None` 鎶涘嚭 `AttributeError`锛岃€屼笉鏄枃妗ｆ墍璇寸殑鈥滄爣娉ㄤ笉鍙敤鈥濄€?
---

## 2. 濂戠害鍋ュ．鎬?
### 2.1 鏅€氭湭瑙佸瓧娈靛悕閫氬父涓嶄細娑堝け锛屼絾鐗瑰畾鍖呰褰㈠紡浼氶潤榛樻紡鎺夊叏閮ㄧ湡瀹炲瓧娈?
`resolve_result()` 瀵规櫘閫氭湭鐭ュ瓧娈典細淇濈暀閿€佸啓鍏?`null`锛屽苟鍔犲叆 `missing_required`銆傝繖涓€鐐圭鍚堚€滄樉寮忔姤鍛婄己澶扁€濓紝**鏈彂鐜版櫘閫氭湭鐭ュ瓧娈靛悕琚棤澹板悶鎺?*銆?
浣?`fields_of()` 瀛樺湪鍙鐜扮殑瑙ｆ瀽閿欒銆?
**浣嶇疆锛?* `contract.py:138-143`銆?
`descriptor` 鍙鍖呭惈 `description` 灏变负鐪燂紱鑰?`fields` 鍖呰鍙湁鍖呭惈 `properties/required_fields/fields` 鏃舵墠缁х画閫掑綊銆?
**鏈€灏忓弽渚嬶細**

```python
contract = {
    "fields": {
        "description": "declared outputs",
        "p_value": {"type": "number"},
        "brand_new_required": {"type": "string"}
    }
}
```

`fields_of()` 瀹為檯鍙繑鍥烇細

```python
{"fields": {...}}
```

缁撴灉锛?
- `p_value` 鍜?`brand_new_required` 娌℃湁鍑虹幇鍦ㄧ粨鏋滈《灞傘€?- 瀹冧滑涔熸病鏈夊嚭鐜板湪 `output_contract_echo.fields`銆?- `missing_required` 鍙湁 `["fields"]`銆?
鍥犳鐪熷疄蹇呭～瀛楁鍙婂叾缂哄け鐘舵€侀兘琚潤榛橀仐婕忎簡銆?
姝ゅ锛宍sample_size`/`n` 铏芥湁鍒悕锛屼絾 canonical 娌℃湁瀵瑰簲鏍瑰瓧娈碉紝瀹為檯鏃犳硶瑙ｆ瀽锛沗field_map` 涔熸湭瀹炵幇鈥斺€擿resolve_result()` 榛樿 `field_map=None`锛宍main()` 璋冪敤鏃舵病鏈変紶鍏?`case["field_map"]`銆傝繖涓?`SKILL.md:44` 鍜?`references/output_contract.md:14-15` 鐨勮鏄庝笉绗︺€?
### 2.2 绫诲瀷鏍￠獙澶辫触鍚庯紝object/array 琚師鏍锋斁琛?
**浣嶇疆锛?* `contract.py:319-322`銆?
浠讳綍 object/array 绫诲瀷鏍￠獙澶辫触鍚庯紝涓嶈繘鍏?unresolved锛岃€屾槸鐩存帴锛?
```python
typed = value
```

宸插鐜帮細

1. 濂戠害瑕佹眰 `descriptive` 鍐呭繀椤诲瓨鍦ㄥ瓧绗︿覆瀛楁 `must_exist`锛宑anonical 娌℃湁锛涚粨鏋滀粛鏍囪 `resolved`銆?2. 濂戠害瑕佹眰 `figures` 鏁扮粍鍏冪礌鍏ㄩ儴涓?integer锛屽疄闄呮槸瀵硅薄鏁扮粍锛涚粨鏋滀粛鏍囪 `resolved`銆?
鎵€浠?`output_contract_echo.missing_required=[]` 涓嶈兘浣滀负濂戠害鍚堣璇佹嵁銆?
鍏朵粬鏍￠獙缂哄彛鍖呮嫭锛?
- 鏈疄鐜?`minimum/maximum`銆乣pattern` 绛夊父瑙佺害鏉熴€?- 鏈樉寮忔嫆缁濋潪鏈夐檺鏁般€?- 鏈煡 `type` 瀛楃涓查粯璁ゆ斁琛屻€?- 蹇呭～瀛楁缂哄け鏃舵病鏈夋敼鍙橀《灞?`status`锛屼笌 `output_contract.md:19-21` 鐨勬壙璇轰笉绗︺€?
---

## 3. 鍙鐜版€т笌寮傚父澶勭悊

### 3.1 娓呮礂椤哄簭浼氫涪澶卞師濮嬬己澶变俊鎭?
**浣嶇疆锛?* `stat_case.py:157-179`銆乣313-343`銆?
瀹為獙鍗曞厓鑱氬悎鍙戠敓鍦ㄧ己澶辩粺璁′箣鍓嶏紝`aggregate_units()` 鍙堝彧杈撳嚭 unit/group/value 涓夊垪锛屽師濮嬬己澶?token 闅忎箣娑堝け銆?
**鐪熷疄妗堜緥锛歚readings`**

杈撳叆 12 琛岋紝鍏朵腑 `Long exposure/B` 鐨?`signal=NA`锛涜仛鍚堝悗杈撳嚭锛?
```json
"rows_in": 6,
"missing_by_column": {"arm": 0, "signal": 0},
"missing_ratio_by_column": {"arm": 0.0, "signal": 0.0}
```

杩欎笉鏄€滄病鏈夌己澶扁€濓紝鑰屾槸鑱氬悎鍓嶆病鏈夎鏁般€佽仛鍚堝悗鏃犳硶鎭㈠銆傚師濮嬫枃浠惰矾寰勪粛鍦?`sources` 涓紝浣嗕氦浠樼殑 `cleaned.csv` 宸蹭笉鍚繖鏉＄己澶辫褰曘€?
鍙︽湁鐘舵€佺煕鐩撅細`stat_case.py:208-211` 瀵圭己澶辩巼 >50% 鍙坊鍔?uncertainty锛屼笉鏀瑰彉 status銆傛渶灏忓弽渚嬩腑涓ょ粍鍚?3 涓湁鏁堝€笺€? 涓?NA锛岀己澶辩巼 `0.5714`锛屾渶缁堜粛涓?`status="success"`锛屼笌 `SKILL.md:81` 鐨?`partial` 鎵胯涓嶇銆?
### 3.2 涓嶅瓨鍦ㄧ殑鍘婚噸閿細琚褰曚负鈥滃凡鎸変富閿幓閲嶁€?
**浣嶇疆锛?* `stat_analysis.py:528-539`銆乣558-559`銆?
涓嶅瓨鍦ㄧ殑閿杩囨护鎺夊悗锛宍key_idx` 涓虹┖锛屼唬鐮侀€€鍥炩€滅簿纭噸澶嶈淇濈暀鈥濓紱浣嗘姤鍛婁粛浣跨敤璇锋眰鐨?`keys` 澹扮О鎵ц浜?keyed dedup銆?
鏈€灏忓弽渚嬶細

```python
clean_table(
    Table(["g", "v"], [["a", 1], ["a", 1]]),
    {"na"},
    dedup_keys=["does_not_exist"],
)
```

瀹為檯淇濈暀 2 琛岋紝鍗存姤鍛婏細

```text
duplicate_rule = "keyed dedup on does_not_exist"
```

瀹為獙鍗曞厓鑱氬悎杩樺彲鑳芥彁鍓嶅垹闄ゅ０鏄庣殑涓婚敭鍒楋紝閫犳垚鍚岀被鈥滃０绉板幓閲嶃€佸疄闄呮湭鍘婚噸鈥濄€?
### 3.3 涓ゆ瀹屾暣杩愯骞堕潪瀛楄妭涓€鑷?
**浣嶇疆锛?* `stat_case.py:780-785`銆乣874-878`銆?
瀵?`readings` 鍚屼竴杈撳叆杩炵画杩愯涓ゆ锛?
| 鏂囦欢 | 瀛楄妭涓€鑷?|
|---|---|
| `result.json` | 鏄?|
| `cleaned.csv` | 鏄?|
| `fig1.png` | 鏄?|
| `fig1.pdf` | **鍚?* |
| `fig1.svg` | **鍚?* |
| `run-manifest.json` | **鍚?* |

SVG 宸紓鍖呭惈瀹為檯鏃堕棿鎴筹細

```xml
<dc:date>2026-12-11T21:01:59.901063</dc:date>
<dc:date>2026-12-11T21:02:02.811159</dc:date>
```

浠ュ強闅忔満 marker ID銆侾DF 涔熷惈鏃堕棿鍏冩暟鎹€俶anifest 鍥犺緭鍑哄搱甯屼笉鍚岃€屼笉鍚屻€?
杩欎笌 `SKILL.md:55` 鐨勨€滀袱娆¤繍琛屽瓧鑺備竴鑷粹€濅互鍙婂弬鑰冩枃妗ｇ殑纭畾鎬у０鏄庝笉绗︺€?
### 3.4 杈圭晫杈撳叆鐨勫疄娴嬬粨璁?
**鏈彂鐜板彲澶嶇幇闂锛?*

- 绌烘暟鎹€佸彧鏈夎〃澶达細`insufficient_input`銆?- 鍗曠粍鎴栦换涓€缁?n<3锛氫笉缁欐楠岋紝`partial`銆?- 涓ょ粍姣旇緝鐨勯浂鏂瑰樊锛氫笉缁?t 缁熻閲忥紝`partial`銆?- GB18030 鏁版嵁锛氭纭В鐮侊紱璇ョ敤渚嬩负 `partial` 鏄洜涓轰袱缁勫悇 n=2锛屼笉鏄紪鐮佸け璐ャ€?- SQLite 鏌ヨ寮曠敤涓嶅瓨鍦ㄨ〃锛歟xit 0锛屽啓缁撴瀯鍖?`failed`锛岄敊璇负 `no such table: nope`锛屾病鏈変吉閫犳垚鍔熴€?
**浠嶆湁闂锛?*

- 鏃?scipy 鐨勫皬 df t 鍖洪棿浣跨敤閿欒涓寸晫鍊硷紝瑙?1.5銆?- 鏃?scipy 鐨勭З妫€楠屽垎鏀細宕╂簝骞惰鍖呰鎴?`analysis failed`锛屼笉鏄瘹瀹炵殑鈥滄柟娉曚笉鍙敤鈥濄€?- 楂樼己澶辩巼浠嶄负 `success`锛岃 3.1銆?- `check_result.py:22-23` 瀹為檯瀵煎叆鐢熶骇鏂?`stat_analysis/stat_io`锛屽苟闈炲叾鏂囨。澹扮О鐨勭嫭绔嬪疄鐜帮紱`:78-107` 鍙噸绠楀垎缁勬弿杩帮紝涓嶅绠楁晥搴旈噺銆丆I銆佺浉鍏虫垨鍒嗙被缁撴灉銆備笂杩伴敊璇璁¤緭鍑鸿兘 PASS 姝ｆ槸杩欎竴瑕嗙洊缂哄彛鐨勭洿鎺ヨ瘉鎹€?
---

## 4. 鍙瘉浼殑鏀硅繘鐐癸紙鎸変弗閲嶅害锛屾渶澶?5 鏉★級

### 1锛夎璁¤瘑鍒細鎶婂皬鏍锋湰杩炵画鐩稿叧銆侀厤瀵规暟鎹矾鐢卞埌閿欒鍒嗘瀽

- **闂锛?* `numeric_or_category` 鍚屾椂琚厑璁镐綔鍒嗙粍鍒楋紝鍗磋鎺掗櫎鍦ㄦ暟鍊煎垪澶栵紱閰嶅缁撴瀯鏈繘鍏ユ楠岄€夋嫨銆?- **璇佹嵁锛?* 5 瀵?`x,y` 鏁版嵁鍦?task 鏄庣‘瑕佹眰 correlation 鏃朵粛杈撳嚭 `group="x", value="x"`锛涢厤瀵圭ず渚嬭緭鍑?0 涓嫭绔嬪崟鍏冦€?- **寤鸿锛?* 绫诲瀷鎺ㄦ柇搴斿尯鍒嗏€滀綆鍩烘暟杩炵画鍙橀噺鈥濆拰鈥滃垎绫荤紪鐮佲€濓紱鐩稿叧浠诲姟浼樺厛妫€鏌ヤ袱鍒楀畬鏁存暟鍊煎锛涙樉寮忛厤瀵硅璁″繀椤讳娇鐢ㄩ厤瀵规楠岋紝涓嶈兘鐢ㄨ法鏃堕棿鑱氬悎鏇夸唬銆?- **濡備綍楠岃瘉锛?* 鍥哄畾涓婅堪涓や釜 CSV锛屾柇瑷€璁″垝鍒嗗埆涓?correlation 鍜?paired comparison锛涘姞鍏?`x,y` 鍚?5 涓笉鍚屽€肩殑鍥炲綊娴嬭瘯銆?
### 2锛壪壜?鍏紡閿欒

- **闂锛?* 鍒嗘瘝璇敤 `SS_total + MS_within`銆?- **璇佹嵁锛?* iris 鎶ュ憡 0.9985銆亀ine 鎶ュ憡 0.9947锛涙爣鍑嗛噸绠楀垎鍒负 0.9275銆?.6990銆?- **寤鸿锛?* 鏀逛负 `(SS_between-(k-1)MS_within)/(SS_total+MS_within)`锛屽苟澧炲姞 `0 鈮?蠅虏 鈮?畏虏` 鐨勪笉鍙橀噺妫€鏌ャ€?- **濡備綍楠岃瘉锛?* 閲嶈窇 iris/wine锛屼笌鐙珛鍏紡閫愬€兼瘮杈冿紱鐢ㄩ殢鏈轰笉骞宠　鍒嗙粍鏁版嵁妫€鏌ヤ笂杩颁笉鍙橀噺銆?
### 3锛塸 鍊艰垗鍏ュ鑷存樉钁楁€х粨璁哄弽杞?
- **闂锛?* 鐢ㄨ垗鍏ュ悗鐨?`0.0` 鍒ゆ柇鏄捐憲鎬э紝涓?`(p or 1)` 鎶?0 褰撶己澶便€?- **璇佹嵁锛?* concrete銆乮ris銆亀ine 鐨勬枃鏈笌 `statistical_significance` 瀛楁浜掔浉鐭涚浘銆?- **寤鸿锛?* 鎵€鏈夊垽鏂娇鐢ㄥ師濮嬫诞鐐?p锛涘簭鍒楀寲鏃朵繚鐣欑瀛﹁鏁版硶鎴栧師濮嬬簿搴︺€?- **濡備綍楠岃瘉锛?* 瀵?`p < 1e-4`銆乣p = 0`銆乣p = 0.04` 涓夌被澶瑰叿锛屾柇瑷€鏂囨湰銆佺粨鏋勫寲瀛楁鍜岄《灞?status 涓€鑷淬€?
### 4锛夊缁勫紓鏂瑰樊浠嶇洿鎺ヤ娇鐢ㄦ櫘閫?ANOVA

- **闂锛?* Brown鈥揊orsythe 缁撴灉鏈弬涓?鈮? 缁勬楠岄€夋嫨銆?- **璇佹嵁锛?* wine 鐨?BF p=0.0003锛屼粛鎶ユ櫘閫?ANOVA F=198.3504锛沇elch F鈮?49.8176锛屼笖鏃犲紓鏂瑰樊 caveat銆?- **寤鸿锛?* 寮傛柟宸樉钁楁椂浣跨敤 Welch ANOVA鎴栭鍏堝０鏄庣殑绋冲仴鏇夸唬锛涜嫢浠嶆姤鏅€?ANOVA锛屽繀椤绘槑纭墠鎻愯繚鑳屽強褰卞搷銆?- **濡備綍楠岃瘉锛?* 鏋勯€犲悓鍧囧€笺€佷笉鍚屾柟宸殑涓夌粍鏁版嵁锛屾柇瑷€涓嶅啀闈欓粯閫夋嫨鏅€?ANOVA锛屽苟澶嶆牳鎵€閫夋柟娉曠殑 F銆佽嚜鐢卞害鍜?p銆?
### 5锛夊绾︽牎楠屼笌鑷鍙缁曡繃

- **闂锛?* 鍖呰瀛楁瑙ｆ瀽涓㈠瓧娈碉紱object/array 鏍￠獙澶辫触琚師鏍锋斁琛岋紱鑷澶嶇敤鐢熶骇浠ｇ爜涓旇鐩栦笉瓒炽€?- **璇佹嵁锛?* 甯?`description` 鐨?`fields` 鍖呰鍙繑鍥?`["fields"]`锛涘祵濂?required銆佹暟缁?item 绫诲瀷閿欒浠嶆爣璁?resolved锛涢敊璇璁＄粨鏋滆嚜妫€ PASS銆?- **寤鸿锛?* 鐢ㄤ弗鏍肩殑 schema 瑙ｆ瀽鍣紱浠讳綍绫诲瀷澶辫触蹇呴』杩涘叆 unresolved锛涘疄鐜?`case.field_map`锛涜嚜妫€鐙珛閲嶇畻鏁堝簲閲忋€丆I銆佸绾︾害鏉熷拰娓呮礂琛屾祦锛屽苟妫€鏌ヨ繍琛岀‘瀹氭€с€?- **濡備綍楠岃瘉锛?* 灏嗕笂杩板绾﹀弽渚嬬撼鍏ユ祴璇曪紱鏂█缂哄け蹇呭～瀛楁銆佸祵濂楃被鍨嬮敊璇€乤rray item 閿欒鍧囬潪闆堕€€鍑猴紱瀵瑰悓涓€杈撳叆涓ゆ瀹屾暣杩愯鐨勭洰褰曞搱甯屽仛姣斿銆?
