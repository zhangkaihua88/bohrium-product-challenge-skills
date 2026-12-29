"""Generate the separate synthetic fixture in a fresh directory and exercise the normal CLI."""
from pathlib import Path
import shutil, subprocess, sys
here=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
root.mkdir(parents=True,exist_ok=False)
for sub in ['input','work']: (root/sub).mkdir()
for file in ['case.json','paper.md']: shutil.copyfile(here/'demo'/file,root/'input'/file)
shutil.copyfile(here/'demo/plan.json',root/'work/plan.json')
for cmd in [[here/'demo/template.py','input/seminar.pptx'],[here/'deck.py','scan'],[here/'deck.py','build']]:
    subprocess.run([sys.executable,'-B','-X','utf8',*cmd],cwd=root,check=True)
