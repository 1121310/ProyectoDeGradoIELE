"""Comprobaciones locales sin capturar red ni publicar Modbus."""
import sys
sys.dont_write_bytecode=True
import json
import time
import threading
import numpy as np
from motor import Motor, DetectorInicio, frecuencia, ROOT, catalogo

def main():
    t=np.arange(1904)/4800
    assert abs(frecuencia(np.sin(2*np.pi*60*t))-60)<.01
    assert frecuencia(np.zeros(1904)) is None
    detector=DetectorInicio()
    x=np.tile(np.sin(2*np.pi*60*np.arange(4800)/4800)[:,None],(1,6))
    for i in range(0,4800,48):detector.step(x[i:i+48],i+48,True)
    assert detector.candidate is None and detector.armed
    detector.step(x[:48]*3,4848,False)
    assert detector.candidate is not None
    detector.reset(); assert detector.candidate is None and not detector.armed
    report=[]
    cases=catalogo()
    for prefix in ['CapBank','LoadTransfer','Recierre','IA']:
        case=str(next(c for c in cases if c.startswith(prefix)))
        rows=[]
        motor=Motor(dict(mode='Caso del dataset',case=case,modbus=False),rows.append)
        motor.run()
        errors=[r['error'] for r in rows if 'error' in r]
        waves=[r for r in rows if 'wave' in r]
        assert not errors, errors
        assert waves, 'No se produjeron inferencias'
        assert all(np.shape(r['wave'])[1]==6 for r in waves)
        assert all(np.isfinite(r['probs']).all() for r in waves)
        assert all(b['t']>a['t'] for a,b in zip(waves,waves[1:]))
        report.append(dict(caso=case,inferencias=len(waves),clases=sorted(set(r['confirmed'] for r in waves)),modelo_ms_mediana=float(np.median([r['calc'] for r in waves]))))
    # Abrir y ejercitar la interfaz real sin iniciar conexiones.
    import tkinter as tk
    from app import App
    root=tk.Tk(); root.withdraw(); app=App(root)
    root.update(); root.update_idletasks(); root.destroy()
    (ROOT/'verificacion.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(report,indent=2,ensure_ascii=False))

if __name__=='__main__':main()
