"""Compile the real PM callbacks, IRQ gate, deferred replay and I2C completion check."""
from pathlib import Path
import tempfile,subprocess,re,sys
assert __debug__
root=Path(__file__).resolve().parent
src=(Path(sys.argv[1])/'drivers612/touch' if len(sys.argv)>1 else root)/'src'
def function(file,name):
 text=(src/file).read_text()
 matches=re.findall(r'^(?:static )?(?:void|int) '+name+r'\([^\n]*\)\n\{.*?^\}',text,re.S|re.M)
 assert len(matches)==1,name
 return matches[0]+'\n'
common='sec_common_fn.c'
core='stm/stm_core.c'
i2c='stm/stm_i2c.c'
read=function(i2c,'stm_ts_i2c_read')
read=read[read.index('\tif (!ts->plat_data->resume_done.done)'):read.index('#if IS_ENABLED(CONFIG_INPUT_SEC_SECURE_TOUCH)')]
irq=(src/core).read_text()
irq=irq[irq.index('\tret = sec_input_handler_start('):]
irq=irq[:irq.index('\tmutex_lock(&ts->eventlock);')]
code=''.join((function(common,'sec_input_handler_wait_resume_work'),function(common,'sec_input_handler_start'),
              function(core,'stm_ts_pm_suspend'),function(core,'stm_ts_pm_resume'),
              function(i2c,'stm_ts_i2c_pm_suspend'),function(i2c,'stm_ts_i2c_pm_resume'),
              function(core,'stm_ts_get_event')))
for f,p in [('stm/stm_reg.h','MAX_EVENT_COUNT'),('sec_input.h','SEC_TS_WAKE_LOCK_TIME')]:
 line=re.search(r'^#define\s+'+p+r'\s+\d+',(src/f).read_text(),re.M)[0]
 code=line+'\n'+code
text=(root/'stm-pm-stub.c').read_text().replace('/* DRIVER */',code).replace('/* READ */',read).replace('/* IRQ */',irq)
with tempfile.TemporaryDirectory() as w:
 path=Path(w)
 (path/'test.c').write_text(text)
 subprocess.run(['clang','-Wall','-Werror','-Wno-unused-function','-fno-sanitize-recover=all','-fsanitize=address,undefined','-o',path/'test',path/'test.c'],check=True)
 sys.exit(subprocess.run([path/'test'],timeout=5).returncode)
