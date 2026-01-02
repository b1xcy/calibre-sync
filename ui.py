# -*- coding: utf-8 -*-
from PyQt5.Qt import QAction
from calibre.gui2.actions import InterfaceAction
from calibre.gui2 import question_dialog, info_dialog, error_dialog

from .main import MainDialog
from .config import ConfigWidget

class InterfacePlugin(InterfaceAction):
    name = 'OPDS同步'
    action_spec = ('OPDS同步', None, '从OPDS服务器同步书籍', ())
    
    def genesis(self):
        self.qaction = self.create_action(
            spec=self.action_spec,
            attr='qaction'
        )
        self.qaction.triggered.connect(self.show_dialog)
        self.gui.addAction(self.qaction)
        
        # 保存当前打开的对话框实例
        self.current_dialog = None
    
    def show_dialog(self):
        """显示主对话框"""
        dlg = MainDialog(self.gui)
        # 保存对话框实例的引用
        self.current_dialog = dlg
        dlg.exec_()
        # 对话框关闭后，清理引用
        self.current_dialog = None
    
    def apply_settings(self):
        """应用新配置
        
        当用户在首选项中保存配置后，Calibre会调用此方法
        我们可以在这里重新加载配置，确保插件使用最新的配置
        """
        from .config import prefs
        logger = logging.getLogger('calibre_plugins.opds_sync')
        logger.debug("应用新配置")
        
        # 如果当前有对话框打开，通知它更新配置
        if self.current_dialog:
            logger.debug("更新当前打开的对话框配置")
            # 检查调试窗口配置是否变化
            enable_debug = prefs.get('enable_debug', True)
            logger.debug(f"新的调试窗口配置: {enable_debug}")
            # 更新调试窗口
            self.current_dialog._update_debug_window()