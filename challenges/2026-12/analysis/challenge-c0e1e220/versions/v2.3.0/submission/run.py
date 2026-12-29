"""One call reads the original input, produces the case deliverables and checks them."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent / "scripts"))
from stat_case import main
if __name__=="__main__":
    sys.exit(main([*sys.argv[1:],"--check"]))
