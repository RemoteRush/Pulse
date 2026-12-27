"""Local tests for driver recommendations, verified launch, help and the HUD."""
import hashlib
import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import desktop
import games
import linux_docker
import overlay
import pulse
import sensor_setup
import setup_guide
from test_mesh import metrics


class DetectionTests(unittest.TestCase):
    def test_cpu_names_and_families(self):
        identify = sensor_setup.cpu_family
        self.assertEqual(identify('AMD Ryzen 7 9800X3D 8-Core Processor'),'AMD Ryzen')
        self.assertEqual(identify('AMD Ryzen Threadripper PRO'),'AMD Threadripper')
        self.assertEqual(identify('AMD EPYC 9754'),'AMD EPYC')
        self.assertEqual(identify('Unknown','AuthenticAMD','AMD64 Family 25 Model 97'),'AMD')
        self.assertEqual(identify('Intel(R) Core(TM) Ultra 7'),'Intel')
        self.assertEqual(identify('Unknown','GenuineIntel','Intel64 Family 6 Model 142'),'Intel')
        self.assertFalse(identify('Snapdragon X Plus'))
        self.assertFalse(identify('AMD Ryzen','Other vendor'))
        self.assertFalse(identify('Virtual CPU'))

    def test_temperature_and_driver_state(self):
        info = sensor_setup.Detection
        self.assertTrue(info('AMD Ryzen').offer_driver(None))
        self.assertFalse(info('AMD Ryzen').offer_driver(55))
        self.assertFalse(info('Intel','installed','2.2.0.0').offer_driver(None))
        self.assertTrue(info('AMD','installed','2.0.0').offer_driver(None))
        self.assertFalse(info('Intel','installed','3.0.0').offer_driver(None))
        self.assertFalse(info('AMD','disabled','2.0.0').offer_driver(None))
        self.assertTrue(info('AMD','installed','2.2.0').suggest_setup(None))
        self.assertFalse(info('AMD','installed','2.2.0','installed').suggest_setup(None))
        self.assertFalse(info().offer_driver(None))
        self.assertFalse(info().suggest_setup(None))
        with patch.object(sensor_setup,'WIN',False):
            self.assertEqual(sensor_setup.detect('AMD Ryzen'),info())
            with self.assertRaises(OSError):
                sensor_setup.install('driver')

    @unittest.skipUnless(sensor_setup.WIN,'Windows setup')
    def test_windows_registry(self):
        def registry(path,key):
            if key=='Start':
                return 4 if path.endswith('PawnIO') else 3
            return {'VendorIdentifier':'AuthenticAMD','DisplayVersion':'2.2.0.0',
                    'Identifier':'AMD64 Family 26 Model 68'}[key]
        with patch.object(sensor_setup,'_registry',side_effect=registry):
            info=sensor_setup.detect('AMD Ryzen')
            self.assertEqual((info.driver,info.version,info.reader),('disabled','2.2.0.0','installed'))
            self.assertFalse(info.offer_driver(None))

    @unittest.skipUnless(sensor_setup.WIN,'Windows setup')
    def test_verify_before_launch_and_cancel(self):
        import pywintypes
        from win32com.shell import shell
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(sensor_setup,'package_dir',return_value=Path(folder).resolve()), \
                patch.object(shell,'ShellExecuteEx',side_effect=pywintypes.error(1223,'setup','canceled')) as launch:
            for kind in ('driver','reader'):
                file,original,args=sensor_setup.payload(kind)
                self.assertEqual(len(original),64)
                self.assertEqual(args,'/install' if kind=='reader' else '')
                file.parent.mkdir(parents=True,exist_ok=True)
                with self.assertRaisesRegex(OSError,'missing'):
                    sensor_setup.install(kind)
                file.write_bytes(b'disposable test file')
                with self.assertRaisesRegex(OSError,'verification'):
                    sensor_setup.install(kind)
                launch.assert_not_called()
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                with patch.object(sensor_setup,'payload',return_value=(file,digest,args)):
                    self.assertEqual(sensor_setup.install(kind),1223)
                self.assertEqual(launch.call_args.kwargs['lpFile'],str(file))
                self.assertEqual(launch.call_args.kwargs['lpParameters'],args)
                self.assertEqual(launch.call_args.kwargs['lpVerb'],'runas')
                launch.reset_mock()

    @unittest.skipUnless(sensor_setup.WIN,'Windows reader')
    def test_helper_validation_and_lock_lifetime(self):
        import pywintypes
        import sensor_hashes
        import win_native
        import win_payload
        from win32com.shell import shell
        with tempfile.TemporaryDirectory() as name, patch.object(shell,'ShellExecuteEx',
                side_effect=pywintypes.error(1223,'setup','canceled')) as launch:
            root = Path(name).resolve()
            folder = root/'Sensors'
            folder.mkdir()
            test_file = folder/'PulseSensors.exe'
            test_file.write_bytes(b'disposable helper fixture')
            expected = {test_file.name:hashlib.sha256(test_file.read_bytes()).hexdigest()}
            with patch.object(sensor_hashes,'FILES',expected),patch.object(sensor_setup,'package_dir',return_value=root):
                with win_payload.sensor_files(folder,expected):
                    with self.assertRaises(OSError):
                        test_file.write_bytes(b'attempted replacement')
                self.assertFalse(win_native.start_helper())
                self.assertEqual(launch.call_count,1)
                (folder/'unlisted.dll').write_bytes(b'extra')
                with self.assertRaisesRegex(OSError,'Unexpected'):
                    win_native.start_helper()
                test_file.write_bytes(b'changed')
                with self.assertRaisesRegex(OSError,'verification'):
                    win_native.start_helper()
                self.assertEqual(launch.call_count,1)


class GameDetection(unittest.TestCase):
    def test_prepared_name_validation(self):
        self.assertEqual(games.fps_program('Example Game.exe'),'example game.exe')
        for invalid in ('--timed.exe','x.exe"','C:/x.exe','x\n.exe','game*.exe',None):
            self.assertEqual(games.fps_program(invalid),'')

    def test_activity_retention_and_private_file(self):
        from activity import Activity,LIMIT
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'activity.json'
            log = Activity(path)
            for i in range(LIMIT+5):
                log.add('Pulse',f'Event {i}\nreadings')
            log.flush(True)
            restored = Activity(path)
            self.assertEqual(len(restored.events),LIMIT)
            self.assertEqual(restored.events[0][2],'Event 5 readings')
            self.assertEqual(restored.events[-1][2],f'Event {LIMIT+4} readings')

    def test_folders_engines_and_exclusions(self):
        def found(path,kind='game',full=False,steam=False,rules=None):
            return games.Window((60,123),path,kind,full,steam=steam).is_game(rules or {})
        for path in [r'D:\SteamLibrary\SteamApps\common\Example\play.exe',
                     '/mnt/data/steamapps/common/Example/native',
                     r'C:\XboxGames\Example\Content\client.exe',
                     r'F:\Epic Games\Example\play.exe','Example-Win64-Shipping.exe',
                     'Example.x86_64']:
            self.assertTrue(found(path),path)
        self.assertTrue(found('example.exe','UnityWndClass'))
        self.assertTrue(found('example.exe','UnrealWindow'))
        self.assertTrue(found('client',steam=True))
        self.assertTrue(found('wine64','steam_app_710'))
        self.assertTrue(found('arena',full=True))
        self.assertFalse(found('arena'))
        for path in ('explorer.exe','vlc.exe','chrome.exe','msedge.exe','firefox','mpv','Discord.exe',
                     'steamwebhelper.exe','/steamapps/common/example/Launcher.exe',
                     r'D:\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe',
                     '/gog games/town/unins000.exe','/steamapps/common/Example/CrashHandler.exe'):
            self.assertFalse(found(path,full=True),path)
        self.assertFalse(found('unknown.exe','Chrome_WidgetWin_1',True))
        self.assertFalse(found('/steamapps/commonality/client.exe'))
        self.assertTrue(found('/home/test/Arena.bin',rules={'arena.bin':True}))
        self.assertFalse(found('Arena.exe','UnityWndClass',True,rules={'arena.exe':False}))
        with patch.object(games,'WIN',False):
            self.assertTrue(found('/usr/bin/wine','Arena.EXE',rules={'arena.exe':True}))
        self.assertEqual(games.rules({'a.exe':False,'Bad':1,'/tmp/xx':True,'Run.exe':True,
                                      'multi\nline':True,0:True}),{'a.exe':False,'run.exe':True})
        self.assertEqual(len(games.rules({str(i):True for i in range(200)})),games.MAX_RULES)

    def test_source_failure_releases_connection_and_backs_off(self):
        focus = games.GameFocus()
        focus.source = probe = Mock()
        probe.read.side_effect = OSError('display gone')
        self.assertIsNone(focus.current({}))
        probe.close.assert_called_once()
        self.assertIsNone(focus.source)
        self.assertGreater(focus.next_check,time.monotonic())

    def test_compact_size_and_display_selection(self):
        screens = [(0,0,1920,1080),(-1600,-200,0,700)]
        self.assertEqual(overlay.select_display(screens,0,(-500,100)),screens[1])
        self.assertEqual(overlay.select_display(screens,1,None),screens[1])
        self.assertEqual(overlay.select_display(screens,7,(9999,9000)),screens[0])
        cfg = pulse.DEFAULT
        scale = overlay.ZOOM[cfg['overlay_size']]
        hud = overlay.Hud(1500,scale,cfg,{}).render(metrics(),fps=144)
        self.assertEqual(hud.height,24)
        self.assertLessEqual(hud.width,305)
        for index,point in enumerate(((-1598,-198),(-2-hud.width,-198),
                                      (-1598,674),(-2-hud.width,674))):
            self.assertEqual(overlay.position(screens[1],index,hud.size,overlay.EDGE),point)


class OverlayTests(unittest.TestCase):
    def test_sizing_displays_and_metrics(self):
        negative = (-1600,-900,0,0)
        self.assertEqual(overlay.position(negative,3,(300,200),16),(-316,-216))
        self.assertEqual(overlay.position(negative,0,(300,200),16),(-1584,-884))
        data = metrics(40)
        data['gpus'] += [dict(load=None,temp=40),dict(load=91,temp=61)]
        self.assertEqual(overlay.busiest(data['gpus'])['temp'],61)
        self.assertEqual(list(overlay.drive_labels(data)),[('C:',41)])
        self.assertEqual(list(overlay.drive_labels({'drives':[{'volumes':[{'label':'/mnt/data'}],
                                                            'temp':None}]})),[('#1',None)])
        data['drives'] *= 4
        for scale in (1,1.25,1.5,2):
            hud = overlay.Hud(1200,scale,pulse.DEFAULT,{})
            self.assertEqual(hud.render(data).height,round(28*scale))
            self.assertEqual(hud.render(data,'Waiting').height,round(28*scale))
            self.assertLess(hud.render(data).width,round(450*scale))
            data['gpus'].clear()
            data['cpu']['temp']=None
            self.assertTrue(hud.render(data,'Paused'))
            self.assertTrue(hud.render(None))

    def test_preferences_and_tray(self):
        self.assertIn('overlay',dict(desktop.MENU))
        self.assertIn('setup',dict(desktop.MENU))
        with tempfile.TemporaryDirectory() as folder, patch.object(pulse,'SETTINGS',Path(folder)/'prefs'):
            pulse.SETTINGS.write_text('{"overlay":true,"overlay_corner":4,"overlay_display":-1,'
                                      '"overlay_large":true,"overlay_drives":false}')
            self.assertEqual(pulse.preferences(),dict(pulse.DEFAULT,overlay_size=2))
            pulse.SETTINGS.write_text('{"overlay_metrics":["cpu_temp","invalid","fps","fps"],'
                                      '"overlay_hidden_drives":["d0",4,null],"overlay_size":1}')
            self.assertEqual(pulse.preferences(),dict(pulse.DEFAULT,overlay_size=1,
                overlay_metrics=('fps','cpu_temp'),overlay_hidden_drives=('d0',)))
            pulse.SETTINGS.write_text('{"overlay_metrics":[],"overlay_size":true}')
            self.assertEqual(pulse.preferences(),pulse.DEFAULT)


class DockerTests(unittest.TestCase):
    listing = ('b|web|running|Up 4 hours (healthy)|nginx:stable\n'
               'a|cache|running|Up 1 minute (unhealthy)|redis:7\n'
               'c|worker|exited|Exited (1) 3 minutes ago|jobs:1\n')

    def test_local_dashboard_only(self):
        with patch('dashboard.os') as system:
            system.name = 'posix'
            for width in (660, 820, 1024):
                scene = pulse.Dashboard(width, 1, pulse.DEFAULT, {})
                scene.render(metrics())
                targets = dict(scene.targets)
                self.assertLess(targets['sessions'][2], targets['docker'][0])
                self.assertLess(targets['docker'][2], width)
                peer = dict(status='Live', name='Peer', host='other')
                scene = pulse.Dashboard(width, 1, pulse.DEFAULT, {})
                scene.render(metrics(), remote=peer)
                self.assertNotIn('docker', dict(scene.targets))

    def test_usage_sort(self):
        rows, _ = linux_docker.snapshot(Mock(side_effect=[self.listing,
            'a|9%|999MiB / 64GiB|1B / 0B|1MB / 2GB\nb|101%|1GiB / 2GiB|0B / 9B|900MB / 1MB']))
        sizes = linux_docker.DiskSizes()
        query = Mock(return_value='a|990MB (virtual 8GB)\nb|1.1GB (virtual 2GB)\nc|unknown')
        sizes.apply(rows, query)
        sizes.apply(rows, query)
        query.assert_called_once_with(linux_docker.SIZES)
        for column in ('CPU', 'RAM used', 'Disk space', 'Disk I/O'):
            first = 'abc' if column == 'Disk I/O' else 'bac'
            for descending in (True, False):
                actual = linux_docker.ordered(rows, column, descending)
                self.assertEqual(''.join(r.id for r in actual), first if descending else first[1::-1]+'c')
        sizes.next_check = 0
        sizes.apply(rows, Mock(side_effect=TimeoutError()))
        self.assertTrue(all(r.space == '—' for r in rows))

    def test_join_by_id(self):
        stats = ('a|112%|2GiB / 8GiB|1MB / 2MB|3MB / 4MB\n'
                 'replacement|5%|1GiB|0B|0B\n')
        query = Mock(side_effect=[self.listing, stats])
        rows, partial = linux_docker.snapshot(query)
        self.assertTrue(partial)
        self.assertEqual([r.name for r in rows], ['cache', 'web', 'worker'])
        self.assertIn('unhealthy', rows[0].status)
        self.assertEqual(rows[0].usage, ('112%', '2GiB / 8GiB', '1MB / 2MB', '3MB / 4MB'))
        self.assertEqual(rows[1].usage, rows[2].usage)
        self.assertEqual(rows[1].usage[0], '—')

    def test_empty_offline_and_partial(self):
        query = Mock(return_value='')
        self.assertEqual(linux_docker.snapshot(query), ([], False))
        query.assert_called_once_with(linux_docker.LIST)
        rows, partial = linux_docker.snapshot(Mock(side_effect=[self.listing, TimeoutError()]))
        self.assertTrue(partial)
        self.assertEqual(len(rows), 3)
        with self.assertRaises(OSError):
            linux_docker.snapshot(Mock(side_effect=OSError()))
        with self.assertRaises(ValueError):
            linux_docker.snapshot(lambda args: 'invalid')

    def test_local_only(self):
        with patch.dict(os.environ, DOCKER_HOST='ssh://remote', DOCKER_CONTEXT='remote',
                        XDG_RUNTIME_DIR='/run/user/1234'), patch.object(Path, 'is_socket', return_value=False):
            self.assertEqual(linux_docker.local_host(), 'unix:///var/run/docker.sock')
            os.environ['DOCKER_HOST'] = 'unix:///custom/docker.sock'
            self.assertEqual(linux_docker.local_host(), 'unix:///custom/docker.sock')
        if os.name != 'nt':
            self.assertIn('docker', dict(desktop.MENU))
            with patch.dict(os.environ, DOCKER_HOST='', XDG_RUNTIME_DIR='/run/user/1234'), \
                    patch.object(Path, 'is_socket', return_value=True):
                self.assertEqual(linux_docker.local_host(), 'unix:///run/user/1234/docker.sock')


class SettingsAndOverlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for mock in (patch.object(pulse,'SETTINGS',Path(tmp.name)/'test.json'),
                     patch.object(pulse.Worker,'start'),patch.object(pulse.Worker,'join')):
            mock.start()
            self.addCleanup(mock.stop)
        self.errors=[]
        self.root = tk.Tk()
        self.root.report_callback_exception=lambda *err:self.errors.append(err)
        self.app = pulse.Pulse(self.root)
        self.addCleanup(self.finish)
        self.app.data = metrics(30)
        self.app.hotkey = True
        self.root.update()
        self.app.draw()

    def finish(self):
        self.app.close()
        self.assertFalse(self.errors,self.errors)
        self.app = self.root = None

    def test_docker_window(self):
        def sample(cancel, results, sizes):
            rows, _ = linux_docker.snapshot(Mock(side_effect=[DockerTests.listing, '']))
            results.put((rows, 'Sample', True))

        with patch.object(linux_docker, 'collect', sample), patch.object(pulse, 'WIN', False):
            self.app.action('docker')
            view = self.app.docker_window
            self.app.desktop_action('docker')
            self.assertIs(view, self.app.docker_window)
            deadline = time.monotonic() + 3
            while view.rows is None and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.01)
            self.assertEqual(view.table.get_children(), ('a', 'b', 'c'))
            view.rows[0].space = '800MB'
            view.rows[1].space = '1GB'
            view.sort_by('Disk space')
            self.assertEqual(view.table.get_children(), ('b', 'a', 'c'))
            view.search.set('NGINX')
            self.assertEqual(view.table.get_children(), ('b',))
            view.search.set('')
            view.display(view.rows, 'Updated')
            self.assertEqual(view.table.get_children(), ('b', 'a', 'c'))
            self.app.action('pause')
            self.assertTrue(view.paused)
            self.assertEqual(self.app.docker_feed.next_check, 0)
            self.app.action('pause')
            self.assertFalse(view.paused)
            self.app.hide()
            self.assertIsNone(self.app.docker_window)
            self.assertFalse(view.winfo_exists())

    def test_activity_view_and_preparation_preference(self):
        pulse.SETTINGS.write_text('{"fps_prepare":"arena.exe"}',encoding='utf-8')
        self.assertEqual(pulse.preferences()['fps_prepare'],'arena.exe')
        guide = setup_guide.Guide(self.app,'Activity')
        self.assertIn('started • dashboard • refresh every',guide.log_rows.get('1.0','end'))
        self.app.log('FPS','Frame readings received.')
        guide.log_filter.set('FPS')
        guide.refresh_activity()
        text = guide.log_rows.get('1.0','end')
        self.assertIn('Frame readings received.',text)
        self.assertNotIn('started • dashboard • refresh every',text)

    def test_game_session_in_tray_and_manual_override(self):
        app = self.app
        app.hide()
        hud = app.overlay
        hud.focus.close()
        hud.focus.source = source = Mock()
        first = games.Window((75,64),'play.exe','UnityWndClass',False,(300,200))
        second = games.Window((310,654),'other.exe','UnrealWindow',False,(300,200))
        def poll(window):
            source.read.return_value = window
            hud.focus.next_check = 0
            hud.poll_game()
            self.root.update_idletasks()
            self.assertTrue(app.hidden)
        with patch.object(overlay,'Counter') as counter:
            counter.return_value.read.return_value = 123
            poll(None)
            counter.assert_not_called()
            poll(first)
            self.assertTrue(hud.active,hud.error)
            self.assertEqual(hud.game,first.key)
            counter.assert_called_once_with(first.key)
            self.assertEqual(hud.photo.height(),round(28*.85*app.scale))
            poll(first)
            self.assertEqual(counter.call_count,1)
            poll(None)
            self.assertFalse(hud.active)
            counter.return_value.close.assert_called_once()
            poll(first)
            app.desktop_action('overlay')
            poll(first)
            poll(None)
            poll(first)
            self.assertFalse(hud.active,'dismissal should survive switching away and back')
            poll(second)
            self.assertTrue(hud.active)
            app.cfg['overlay_auto'] = False
            poll(second)
            self.assertFalse(hud.active)
            source.close.assert_called_once()
            source.reset_mock()
            poll(second)
            source.read.assert_not_called()
            app.desktop_action('overlay')
            self.assertTrue(hud.active)
            self.assertIsNone(hud.game)
            app.cfg['overlay_auto'] = True
            poll(None)
            self.assertTrue(hud.active,'manual strips must remain visible')
            app.desktop_action('overlay')
            self.assertFalse(hud.active)

    def test_automatic_preference_and_game_exceptions(self):
        app = self.app
        guide = setup_guide.Guide(app,'Overlay')
        self.assertTrue(app.cfg['overlay_auto'])
        guide.buttons['overlay_auto'][False].invoke()
        self.assertIs(pulse.preferences()['overlay_auto'],False)
        with patch('tkinter.filedialog.askopenfilename',return_value='/directory/NewGame.exe'):
            guide.add_rule(True)
            self.assertEqual(pulse.preferences()['overlay_rules'],{'newgame.exe':True})
            guide.add_rule(False)
            self.assertEqual(pulse.preferences()['overlay_rules'],{'newgame.exe':False})
            guide.remove_rule('newgame.exe')
            self.assertEqual(pulse.preferences()['overlay_rules'],{})
        guide.buttons['overlay_auto'][True].invoke()
        self.assertTrue(pulse.preferences()['overlay_auto'])
        with patch.object(overlay,'displays',return_value=[(0,0,800,600),(800,0,1600,600)]):
            guide.next_display()
            self.assertFalse(pulse.preferences()['overlay_follow'])
            guide.next_display()
            self.assertEqual(pulse.preferences()['overlay_display'],1)
            guide.next_display()
            self.assertTrue(pulse.preferences()['overlay_follow'])
        guide.close()

    def test_record_session_with_overlay_off(self):
        from processes import Row
        app = self.app
        app.cfg['overlay_auto'] = False
        app.open_sessions()
        view = app.session_window
        self.assertFalse(view.record.get())
        view.record.set(True)
        view.toggle()
        self.assertTrue(pulse.preferences()['record_games'])
        recorder = app.game_history
        game = games.Window((os.getpid(),64),'arena.exe','Example',False)
        row = Row(os.getpid(),'arena.exe',12,2**30,78,2**20,2**19)
        with patch('session_history.Sampler') as sampler, patch('fps.Counter') as counter:
            sampler.return_value.sample.return_value = [row]
            counter.return_value.read.return_value = 91
            counter.return_value.target = game.key
            recorder.update(app,game)
            self.assertFalse(app.overlay.active)
            recorder.pending[0].result(4)
            recorder.update(app,None)
            session = recorder.sessions[0]
            self.assertIs(recorder.current,session)
            self.assertEqual(session.samples[0].system['Game FPS','FPS'],91)
            self.assertEqual(session.samples[0].apps['Game process'],[12,78,1,1,.5])
            view.refresh()
            view.app_list.current(view.app_list.cget('values').index('Game process'))
            view.refresh()
            self.root.update()
            self.assertTrue(view.canvas.find_all())
            view.record.set(False)
            view.toggle()
            self.assertFalse(pulse.preferences()['record_games'])
            self.assertIsNone(recorder.current)
            self.assertEqual(len(session.samples),1)
        view.destroy()

    def test_pages_and_controls(self):
        app=self.app
        with patch.object(sensor_setup,'install') as install,patch.object(app,'request_sensors') as helper:
            guide=setup_guide.Guide(app)
            for key in setup_guide.PAGES:
                guide.tabs[key].invoke()
                self.root.update()
                self.assertEqual(guide.section,key)
                self.assertTrue(guide.body.winfo_ismapped())
            guide.show('Overlay')
            for key,value in (('overlay_corner',3),('overlay_size',2),('overlay_opacity',55)):
                guide.buttons[key][value].invoke()
                self.root.update()
                self.assertEqual(pulse.preferences()[key],value)
            app.hide()
            self.assertIsNone(guide.timer)
            self.assertFalse(guide.win.winfo_exists())
            install.assert_not_called()
            helper.assert_not_called()

    def test_metric_picker_and_capture_lifecycle(self):
        app = self.app
        first = app.data['drives'][0]
        app.data['drives'].append(dict(first,id='d1',volumes=[dict(first['volumes'][0],label='D:')]))
        with patch.object(overlay,'Counter') as counter:
            counter.return_value.read.return_value = 144
            counter.return_value.warning = ''
            guide = setup_guide.Guide(app,'Overlay')
            self.root.update()
            guide.presets[('fps',)].invoke()
            guide.metric_buttons['fps'].invoke()
            self.assertEqual(pulse.preferences()['overlay_metrics'],('fps',))
            counter.assert_not_called()
            guide.buttons['overlay'][True].invoke()
            self.root.update()
            self.assertEqual(app.overlay.fps,144)
            guide.buttons['overlay_opacity'][85].invoke()
            self.root.update()
            self.assertEqual(pulse.preferences()['overlay_opacity'],85)
            self.assertEqual(app.overlay.geometry_key[-1],85)
            self.assertEqual(counter.call_count,1)
            self.assertLess(app.overlay.photo.width(),115*app.scale)
            guide.metric_buttons['gpu_temp'].invoke()
            guide.metric_buttons['fps'].invoke()
            self.assertIsNone(app.overlay.fps)
            self.assertIsNone(app.overlay.counter)
            self.assertEqual(pulse.preferences()['overlay_metrics'],('gpu_temp',))
            counter.return_value.close.assert_called_once()
            guide.presets[tuple(overlay.METRICS)].invoke()
            guide.drive_buttons['d0'].invoke()
            guide.drive_buttons['d1'].invoke()
            self.assertEqual(pulse.preferences()['overlay_hidden_drives'],('d0',))
            guide.presets[overlay.ESSENTIALS].invoke()
            guide.buttons['overlay_size'][2].invoke()
            self.assertEqual(app.overlay.photo.height(),round(28*app.scale*1.45))
            self.assertEqual(guide.dimensions.cget('text'),
                f'{app.overlay.photo.width()} × {app.overlay.photo.height()} px')
            self.assertEqual(counter.call_count,2)
            app.paused = True
            app.overlay.update()
            self.assertIsNone(app.overlay.counter)
            self.assertEqual(app.overlay.fps,144)
            app.paused = False
            app.overlay.update()
            self.assertEqual(counter.call_count,3)
            app.desktop_action('overlay')
            self.assertFalse(app.overlay.active)
            self.assertEqual(counter.return_value.close.call_count,3)
            guide.close()

    @unittest.skipUnless(sensor_setup.WIN,'Windows setup')
    def test_missing_driver_banner_and_installer_cancellation(self):
        app=self.app
        app.data['cpu'].update(temp=None,name='AMD Ryzen')
        app.data['helper']=False
        app.setup_after=0
        with patch.object(sensor_setup,'detect',return_value=sensor_setup.Detection('AMD Ryzen')), \
             patch.object(sensor_setup,'install',return_value=1223) as install:
            app.refresh_setup()
            app.draw()
            self.assertIn('setup',dict(app.targets))
            guide=setup_guide.Guide(app)
            install.assert_not_called()
            guide.install('driver')
            end=time.monotonic()+5
            while guide.busy and time.monotonic()<end:
                self.root.update()
                time.sleep(.02)
            self.assertEqual(guide.notice,'Setup canceled.')
            install.assert_called_once_with('driver')
            app.data['cpu']['temp']=47
            app.draw()
            self.assertNotIn('setup',dict(app.targets))
            guide.install('driver')
            install.assert_called_once()
            guide.close()

    def test_toggle_from_dashboard_and_tray(self):
        app=self.app
        self.assertIn('overlay',dict(app.targets))
        self.assertIn('overlay_setup',dict(app.targets))
        with patch.object(app,'guide') as guide:
            app.action('overlay_setup')
            guide.assert_called_once_with('Overlay')
        with patch('tkinter.messagebox.showwarning'):
            app.action('overlay')
        self.root.update()
        self.assertTrue(app.overlay.active,app.overlay.error)
        w=app.overlay.window
        self.assertTrue(w.winfo_ismapped())
        app.action('pause')
        app.overlay.update()
        self.assertEqual(app.overlay.frame_key[1],'Paused')
        app.hide()
        self.root.update()
        self.assertTrue(w.winfo_ismapped())
        self.assertTrue(app.hidden)
        app.desktop_action('overlay')
        self.assertFalse(app.overlay.active)
        self.assertFalse(w.winfo_exists())
        self.assertTrue(app.hidden)
        with patch('tkinter.messagebox.showwarning'):
            app.desktop_action('overlay')
        self.root.update()
        self.assertTrue(app.overlay.window.winfo_ismapped())
        self.assertTrue(app.hidden)
        app.desktop_action('overlay')
        self.assertFalse(app.overlay.active)


    def test_unplug_external_display_during_pause(self):
        app = self.app
        primary,external = (0,0,540,500),(540,0,1100,500)
        app.cfg.update(overlay_display=1,overlay_corner=3)
        app.paused=True
        screens=[primary,external]
        with patch.object(overlay,'displays',new=lambda root:screens), \
             patch('tkinter.messagebox.showwarning'):
            app.toggle_overlay(True)
            self.assertTrue(app.overlay.active,app.overlay.error)
            self.assertEqual(app.overlay.screen,external)
            screens.pop()
            app.overlay.next_display_check=0
            app.overlay.update()
            self.assertEqual(app.overlay.screen,primary)
            self.assertEqual(app.cfg['overlay_display'],1)
            screens.append(external)
            app.overlay.next_display_check=0
            app.overlay.update()
            self.assertEqual(app.overlay.screen,external)

    def test_refresh_cancels_pending_resize_before_close(self):
        app=self.app
        app.schedule_draw(1000)
        first=app.pending
        app.schedule_draw(1000)
        second=app.pending
        self.assertNotIn(first,self.root.tk.call('after','info'))
        self.assertIn(second,self.root.tk.call('after','info'))
        app.draw()
        self.assertIsNone(app.pending)
        self.assertNotIn(second,self.root.tk.call('after','info'))
        app.schedule_draw(1000)
        queued=app.pending,app.poll_id
        app.close()
        for timer in queued:
            self.assertNotIn(timer,self.root.tk.call('after','info'))


if __name__=='__main__':
    unittest.main()
