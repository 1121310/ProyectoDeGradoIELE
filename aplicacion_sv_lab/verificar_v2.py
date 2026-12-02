"""Pruebas aisladas: loop serial virtual, estados UI y modelo real. No abre COM físicos."""
import sys
sys.dont_write_bytecode=True
import time
import threading
import unittest
import tkinter as tk
from serial_monitor import SerialReceiver, serial
from app import App
from motor import Motor, catalogo


def until(predicate, seconds=4):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return True
        time.sleep(.03)
    return False


class SerialTests(unittest.TestCase):
    def test_virtual_rx_idle_and_stop(self):
        handles=[]
        def factory(**kwargs):
            kwargs.pop('port',None)
            handle=serial.serial_for_url('loop://',do_not_open=True,**kwargs)
            handles.append(handle)
            return handle
        receiver=SerialReceiver('loop://',baud=115200,factory=factory)
        receiver.thread.start()
        try:
            self.assertTrue(until(lambda:handles and handles[0].is_open))
            # Único write de las pruebas: bucle virtual local, no hardware.
            handles[0].write(b'PRUEBA_RX_123\x00\xff')
            self.assertTrue(until(lambda:receiver.snapshot()['total']==15))
            self.assertEqual(receiver.snapshot()['state'],'RECIBIENDO')
            self.assertIn('FF',receiver.snapshot()['hex'])
            self.assertTrue(until(lambda:receiver.snapshot()['state']=='SIN RX RECIENTE'))
        finally:
            receiver.stop.set();receiver.thread.join(2)
        self.assertFalse(receiver.thread.is_alive())
        self.assertFalse(handles[0].is_open)
        self.assertEqual(receiver.snapshot()['state'],'OBSERVACIÓN DETENIDA')

    def test_unavailable_port_is_not_reported_active(self):
        def fail(**kwargs):raise serial.SerialException('Acceso denegado de prueba')
        receiver=SerialReceiver('PUERTO_FICTICIO',factory=fail)
        receiver.thread.start();receiver.thread.join(2)
        self.assertEqual(receiver.snapshot()['state'],'ERROR / NO DISPONIBLE')
        self.assertEqual(receiver.snapshot()['total'],0)


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.app=App(self.root)

    def tearDown(self):
        self.app.closing=True;self.app.com_panel.manager.stop_all()
        self.root.destroy()

    def test_progress_and_stale_snapshot(self):
        a=self.app
        a.apply_phase(dict(phase='Ventana',state='LLENANDO',detail='952 / 1904 muestras',progress=.5))
        self.assertAlmostEqual(a.buffer_progress.get(),.5)
        self.assertEqual(a.result.get(),'Llenando ventana')
        a.receive(dict(wave=[],seq=10))
        a.receive(dict(valid=False,seq=11,status='Sin SV recientes; resultado no válido'))
        a.poll()
        self.assertEqual(a.result.get(),'Esperando SV')
        self.assertIsNone(a.last_frame)

    def test_badge_is_not_live_when_only_mode_selected(self):
        self.app.mode.set('Ethernet en vivo');self.app.poll()
        self.assertEqual(self.app.live_badge.cget('text'),'●  SIN ADQUISICIÓN')


class IntegrationTests(unittest.TestCase):
    def test_real_model_events_and_pipeline(self):
        rows=[]
        case=str(next(c for c in catalogo() if c.startswith('Recierre')))
        motor=Motor(dict(mode='Caso del dataset',case=case,modbus=False),rows.append)
        motor.run()
        self.assertFalse([r for r in rows if 'error' in r])
        phases={r['phase'] for r in rows if 'phase' in r}
        self.assertTrue({'Modelo','Adquisición','Ventana','LSTM','Decisión','Registro','Modbus'}<=phases)
        frames=[r for r in rows if 'wave' in r]
        self.assertGreater(len(frames),10)
        self.assertTrue(any(r['confirmed']=='Recierre' for r in frames))
        self.assertEqual(len(frames[-1]['rms']),6)
        self.assertTrue(all(b['seq']>a['seq'] for a,b in zip(rows,rows[1:])))
        self.assertTrue(rows[-1]['done'])


if __name__=='__main__':unittest.main(verbosity=2)
