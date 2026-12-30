import sqlite3
from pathlib import Path
p=Path(__file__).parent/'state'/'tasks.db'
c=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
for (name,) in c.execute("select name from sqlite_master where type='table' order by name"):
 print(name, [x[1] for x in c.execute('pragma table_info("'+name+'")')])
