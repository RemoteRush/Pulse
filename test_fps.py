"""Frame-rate math, source filtering and compact layout regressions."""
import ctypes as c
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import fps
import linux_fps
import overlay
import pulse
from test_mesh import metrics


class RateTests(unittest.TestCase):
    def test_frame_times_and_secondary_surfaces(self):
        rate = fps.FrameRates()
        for index in range(121):
            rate.present(1,index/120)
            if index%2==0:
                rate.present(2,index/120)
        self.assertEqual(rate.rate(),120)
        for index in range(91):
            rate.present(3,1.01+index/60)
        self.assertEqual(rate.rate(),60)
        rate.present(3,12.)
        self.assertIsNone(rate.rate())
        for index in range(1,61):
            rate.present(3,12.+index/120)
        self.assertEqual(rate.rate(),120)
        for t in [0,-1,1,1,float('inf'),float('nan')]:
            rate.present(3,t)
        self.assertEqual(rate.rate(),120)

    def test_cold_start_bursts_and_stale_values(self):
        rate = fps.FrameRates()
        self.assertIsNone(rate.rate())
        for n in range(100):
            rate.present(n,n*.01)
        self.assertIsNone(rate.rate())
        self.assertLessEqual(len(rate.chains),16)
        with patch.object(fps.Counter,'run',lambda self:self.stop.wait(3)):
            counter = fps.Counter()
            try:
                self.assertIsNone(counter.read())
                counter.publish(75)
                self.assertEqual(counter.read(),75)
                counter.sample = 75,time.monotonic()-3.
                self.assertIsNone(counter.read())
            finally:
                counter.close(True)
            self.assertFalse(counter.thread.is_alive())

    def test_present_complete_filter(self):
        self.assertEqual(linux_fps.Complete.ust.offset,24)
        event = linux_fps.Complete(response=35,type=1,event=250,window=4,ust=1234567)
        read = lambda:linux_fps.completion(c.addressof(event),{4:250})
        self.assertEqual(read(),(4,1.234567))
        for field,invalid in [('kind',1),('mode',2),('event',0),('window',5),('type',2),
                              ('response',2),('ust',0)]:
            original = getattr(event,field)
            setattr(event,field,invalid)
            self.assertIsNone(read())
            setattr(event,field,original)

    def test_auto_capture_ignores_other_x11_windows(self):
        with patch.object(linux_fps,'Present') as factory:
            source = factory.return_value
            source.focused.side_effect = (11,12,24)
            source.surfaces.side_effect = lambda w:{11,12} if w==11 else {w} if w else set()
            source.drain.return_value = False
            stop = Mock()
            stop.is_set.side_effect = (False,False,False,True)
            linux_fps.capture(stop,Mock(),(80,11))
            self.assertEqual([args[0][0] for args in source.watch.call_args_list],
                             [{11,12},{12},set()])
            source.disconnect.assert_called_once()


@unittest.skipUnless(os.name=='nt','PresentMon on Windows')
class WindowsFrames(unittest.TestCase):
    def test_auto_capture_does_not_start_for_alt_tab_target(self):
        import win_fps
        stop = Mock()
        stop.is_set.side_effect = [False,False,True]
        stop.wait.return_value = False
        emit = Mock()
        with patch.object(win_fps,'locked_file') as tool, patch.object(win_fps,'_track') as track, \
             patch.object(win_fps,'service_track',return_value=False), \
             patch.object(win_fps,'foreground',side_effect=(15,99,99,99)):
            win_fps.capture(stop,emit,(99,2))
            track.assert_called_once_with(tool.return_value.__enter__.return_value,99,stop,emit)

    def test_reordered_timestamp_and_startup_access_error(self):
        import win_fps
        stream = win_fps.PresentStream(42)
        with self.assertRaises(PermissionError):
            stream.feed(b'Error: Access is denied. (0x80070005)\r\n')
        stream.feed(b'\xef\xbb\xbfApplication,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,FrameType\r\n')
        for i in range(31):
            stream.feed(f'Example, game.exe,42,0x11,DXGI,{i/60},0\r\n'.encode())
        self.assertEqual(stream.rates.rate(),60)

    def test_no_display_events_fall_back_to_submissions(self):
        import win_fps
        stop = Mock()
        stop.is_set.side_effect = [False,False,True]
        stop.wait.return_value = False
        emit = Mock()
        with patch.object(win_fps,'locked_file') as tool, patch.object(win_fps,'_track',side_effect=(True,False)) as track, \
             patch.object(win_fps,'service_track',return_value=False), patch.object(win_fps,'foreground',return_value=99):
            win_fps.capture(stop,emit,(99,2))
            path = tool.return_value.__enter__.return_value
            self.assertEqual(track.call_count,2)
            track.assert_called_with(path,99,stop,emit,submission_only=True)

    def test_official_service_prevents_new_trace_when_it_provides_fps(self):
        import win_fps
        stop = Mock()
        stop.is_set.side_effect = [False,True]
        stop.wait.return_value = False
        emit = Mock()
        with patch.object(win_fps,'locked_file'), patch.object(win_fps,'_track') as trace, \
             patch.object(win_fps,'service_track',return_value=True) as service, \
             patch.object(win_fps,'foreground',return_value=99) as focused:
            win_fps.capture(stop,emit,(99,2))
            service.assert_called_once_with(99,stop,emit,focused)
            trace.assert_not_called()

    def test_service_swap_chains_ignore_unavailable_rates(self):
        from presentmon_service import pick_fps
        self.assertEqual(pick_fps([0,float('nan'),114.5,float('inf'),60],5),114)
        self.assertIsNone(pick_fps([0,float('nan'),99999,60],3))
        with self.assertRaises(OSError):
            pick_fps([60],2)

    def test_prelaunch_stream_accepts_only_selected_program_and_resets_on_restart(self):
        import win_fps
        stream = win_fps.PresentStream(program=b'arena.exe')
        stream.feed(b'Application,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,FrameType\n')
        for i in range(30):
            self.assertFalse(stream.feed(f'DWM.exe,42,0x1,DXGI,{i/60},0\n'.encode()))
            stream.feed(f'ARENA.exe,91,0x1,DXGI,{i/60},0\n'.encode())
        self.assertEqual(stream.rates.rate(),60)
        self.assertEqual(stream.pid,b'91')
        stream.feed(b'arena.exe,92,0x1,DXGI,0.8,0\n')
        self.assertEqual(stream.pid,b'92')
        self.assertIsNone(stream.rates.rate())

    def test_split_csv_and_pid_filter(self):
        import win_fps
        stream = win_fps.PresentStream(123)
        blob = (b'warning: restricted process lookup\r\n'
                b'Application,ProcessID,SwapChainAddress,Runtime,SyncInterval,PresentFlags,'
                b'Dropped,TimeInSeconds,msInPresentAPI,msBetweenPresents\r\n')
        for n in range(91):
            blob += f'other.exe,45,0xAA,DXGI,0,0,0,{n/90},1,11\r\n'.encode()
            blob += f'game, beta.exe,123,0xBB,DXGI,0,0,0,{n/60},1,16\r\n'.encode()
        blob += b'bad line\r\ngame.exe,123,0xBB,DXGI,0,0,0,not-a-time,1,16\r\n'
        for n in range(0,len(blob),39):
            stream.feed(blob[n:n+39])
        self.assertEqual(list(stream.rates.chains),[0xBB])
        self.assertEqual(stream.rates.rate(),60)
        with self.assertRaises(PermissionError):
            stream.feed(b'error: failed to start trace session: access denied.\r\n')

    def test_modified_executable_is_never_run(self):
        import win_fps
        with tempfile.TemporaryDirectory() as folder, patch.object(win_fps,'FOLDER',Path(folder)), \
                patch.object(win_fps.subprocess,'Popen') as popen:
            with self.assertRaises(OSError):
                win_fps.verified_tool()
            (Path(folder)/win_fps.TOOL).write_bytes(b'placeholder')
            with self.assertRaises(OSError):
                win_fps.capture(None,None)
            popen.assert_not_called()


class Strip(unittest.TestCase):
    def test_opacity_changes_background_without_fading_text(self):
        for opacity in overlay.OPACITIES:
            cfg = dict(pulse.DEFAULT,overlay_opacity=opacity)
            image = overlay.Hud(1000,1,cfg,{}).render(metrics(),fps=144)
            self.assertEqual(image.getpixel((2,2))[3],round(255*opacity/100))
            self.assertEqual(image.getchannel('A').getextrema()[1],255)
            self.assertEqual(overlay.preview_backdrop(image).size,image.size)
        for invalid in (0,-1,1,101,70.0,True,'opaque',None):
            self.assertEqual(overlay.opacity(invalid),70)

    def test_independent_fields_and_units(self):
        data = metrics()
        data['drives'].append(dict(data['drives'][0],id='d1',volumes=[dict(label='D:')]))
        cfg = dict(pulse.DEFAULT,overlay_metrics=('fps','gpu_temp','cpu_load','ram_used','drive_load'),
                   overlay_hidden_drives=('d0',),fahrenheit=True)
        hud = overlay.Hud(960,1,cfg,{})
        values = [(name,[v for v,_ in slots]) for name,_,slots in hud.groups(data,120)]
        self.assertEqual(values,[('FPS',['120']),('GPU',['120°F']),('CPU',['25%']),
                                 ('RAM',['8.0 GiB']),('D:',['8%'])])
        cfg.update(overlay_metrics=('fps',))
        self.assertLess(hud.render(data,fps=10).width,110)
        self.assertEqual(list(hud.groups({},None))[0][2][0][0],'—')

    def test_size_is_stable_and_wraps_at_screen_edge(self):
        for scale in (1,1.25,1.5,2):
            cfg = dict(pulse.DEFAULT,overlay_metrics=tuple(overlay.METRICS))
            hud = overlay.Hud(1440,scale,cfg,{})
            data = metrics()
            shape = hud.render(data,fps=9).size
            self.assertEqual(shape[1],round(28*scale))
            data['gpus'][0].update(load=100,temp=102)
            data['cpu'].update(load=100,temp=None)
            data['ram'].update(used=15*2**30,load=100)
            self.assertEqual(hud.render(data,fps=1090).size,shape)
            data['drives'] *= 6
            hud.w = 430
            narrow = hud.render(data,fps=60)
            self.assertLessEqual(narrow.width,round(430*scale))
            self.assertGreater(narrow.height,shape[1])
            self.assertEqual(narrow.height%shape[1],0)


if __name__=='__main__':
    unittest.main()
