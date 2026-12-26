"""A synthetic demonstration. Run in an empty, disposable working directory."""
from pathlib import Path
from kb import Book, build, read, write

def demo(folder):
    src, out = folder/'records', folder/'delivery'
    src.mkdir(parents=True)
    text = '# Polarimeter note\nAt 18 °C the signal was 0.72 mV.\n'
    write(src/'note.md', text)
    write(src/'copy.md', text)
    write(src/'old.txt', 'At 18 °C the signal was 0.68 mV.\n')
    write(src/'change.txt', 'Sheet B replaces sheet A after recalibration.\n')
    write(src/'closed.txt', 'unavailable record\n')
    policy = {'prefer': ['note.md'], 'deny': ['closed.txt'],
              'meta': {'note.md': {'version': 'B'}, 'old.txt': {'version': 'A'}},
              'restore': {'restored/reference.md': 'note.md'}}
    build(src, out, policy)
    b = Book(out)
    assert b.by_path['copy.md']['canonical'] == 'note.md'
    assert 'sha256' not in b.by_path['closed.txt']
    r = b.search('temperature', 'signal 18 mV')
    assert {'note.md', 'old.txt'} <= {b.row(h['n'])['path'] for h in r['top']}
    assert b.search('duration', 'durability weeks')['hits'] == 0
    where = {x['path']: x['n'] for x in b.rows}
    result = {'case_id': 'synthetic', 'status': 'partial', 'answers': [
        {'id': 'temperature', 'answer': '18 °C 时 B 表为 0.72 mV，重校后取代 A 表的 0.68 mV。',
         'evidence': b.refs(where['note.md'], where['change.txt'], where['old.txt'])},
        {'id': 'duration', 'answer': '可读材料不能说明数周稳定性，需获准的纵向记录。', 'evidence': []}]}
    report = b.publish(src, result)
    assert report['checked_citations'] == 3
    # Handover searches must leave the sealed query ledger untouched.
    log = (out/'kb/search.jsonl').read_bytes()
    assert b.search('followup', 'signal', only='*.md', show=False)['body_hits'] == 1
    assert (out/'kb/search.jsonl').read_bytes() == log
    clean = (out/'result.json').read_bytes()
    result['answers'][0]['evidence'][0]['quote'] = '0.73 mV'
    try:
        b.publish(src, result)
    except ValueError:
        assert (out/'result.json').read_bytes() == clean
    else:
        raise AssertionError('false quotation accepted')
    print('PASS: alias, permissions, recovery, retrieval, absence, 3 anchors, forged quote rejected')

if __name__ == '__main__':
    import sys
    demo(Path(sys.argv[1]))
