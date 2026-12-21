"""GTK 3 indicator for Linux desktops, using the distribution's native libraries."""
import ctypes as c
from io import BytesIO
import os
from pathlib import Path

from dashboard import icon, MINT
from desktop import MENU
from profile_store import write_bytes

P = c.c_void_p
S = c.c_char_p
I = c.c_int


def function(lib,name,result,*args):
    fn = getattr(lib,name)
    fn.argtypes = args
    fn.restype = result
    return fn


class LinuxTray:
    def __init__(self,directory,callback):
        self.callback = callback
        self.ready = False
        self.handlers = []
        self.indicator = self.legacy = None
        self.gtk = gtk = c.CDLL('libgtk-3.so.0')
        self.obj = obj = c.CDLL('libgobject-2.0.so.0')
        function(gtk,'gtk_disable_setlocale',None)()
        if not function(gtk,'gtk_init_check',I,P,P)(None,None):
            raise OSError('GTK could not connect to the graphical session.')
        self.iterate = function(gtk,'gtk_main_iteration_do',I,I)
        self.pending = function(gtk,'gtk_events_pending',I)
        self.unref = function(obj,'g_object_unref',None,P)
        self.destroy = function(gtk,'gtk_widget_destroy',None,P)
        self.connect = function(obj,'g_signal_connect_data',c.c_ulong,P,S,P,P,P,I)
        self.menu = function(gtk,'gtk_menu_new',P)()
        function(obj,'g_object_ref_sink',P,P)(self.menu)
        add = function(gtk,'gtk_menu_shell_append',None,P,P)
        item = function(gtk,'gtk_menu_item_new_with_label',P,S)
        separator = function(gtk,'gtk_separator_menu_item_new',P)
        self.items = {}
        for key,title in MENU:
            if key in ('local','quit'):
                add(self.menu,separator())
            widget = item(title.encode())
            self.items[key] = widget
            self.signal(widget,'activate',lambda *_args,k=key: self.callback(k),P,P)
            add(self.menu,widget)
        function(gtk,'gtk_widget_show_all',None,P)(self.menu)
        directory = Path(directory)
        directory.mkdir(parents=True,exist_ok=True)
        png = directory/'pulse-monitor.png'
        image = BytesIO()
        icon('logo',64,MINT).save(image,format='PNG')
        write_bytes(png,image.getvalue())
        # Ayatana publishes a StatusNotifierItem and supplies a legacy fallback
        # when the desktop has no StatusNotifierWatcher.
        if os.getenv('DBUS_SESSION_BUS_ADDRESS'):
            for soname in ['libayatana-appindicator3.so.1','libappindicator3.so.1']:
                try:
                    lib=c.CDLL(soname)
                    self.lib=lib
                    create=function(lib,'app_indicator_new_with_path',P,S,S,I,S)
                    self.status=function(lib,'app_indicator_set_status',None,P,I)
                    self.indicator=create(b'pulse-monitor',b'pulse-monitor',0,os.fsencode(directory))
                    if self.indicator:
                        function(lib,'app_indicator_set_menu',None,P,P)(self.indicator,self.menu)
                        function(lib,'app_indicator_set_title',None,P,S)(self.indicator,b'Pulse')
                        self.status(self.indicator,1)
                        break
                except (OSError,AttributeError):
                    self.indicator=None
        if not self.indicator:
            self.legacy=function(gtk,'gtk_status_icon_new_from_file',P,S)(os.fsencode(png))
            self.visible=function(gtk,'gtk_status_icon_set_visible',None,P,I)
            function(gtk,'gtk_status_icon_set_tooltip_text',None,P,S)(self.legacy,b'Pulse')
            self.signal(self.legacy,'activate',lambda *_:self.callback('show'),P,P)
            popup=function(gtk,'gtk_menu_popup',None,P,P,P,P,P,c.c_uint,c.c_uint)
            self.signal(self.legacy,'popup-menu',
                        lambda obj,button,stamp,_:popup(self.menu,None,None,
                               gtk.gtk_status_icon_position_menu,obj,button,stamp),P,c.c_uint,c.c_uint,P)
            self.visible(self.legacy,1)
        self.ready=True

    def signal(self,widget,name,handler,*args):
        cb=c.CFUNCTYPE(None,*args)(handler)
        self.handlers.append(cb)
        self.connect(widget,name.encode(),cb,None,None,0)

    def pump(self):
        for _ in range(32):
            if not self.pending():
                break
            self.iterate(False)

    def close(self):
        self.ready=False
        if self.indicator:
            self.status(self.indicator,0)
            self.unref(self.indicator)
        if self.legacy:
            self.visible(self.legacy,0)
            self.unref(self.legacy)
        self.destroy(self.menu)
        self.unref(self.menu)
        self.pump()
