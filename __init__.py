# -*- coding: utf-8 -*-
from calibre.customize import InterfaceActionBase

__license__ = "GPL v3"
__copyright__ = "2024"
__docformat__ = "restructuredtext en"


class OPDS_Sync(InterfaceActionBase):
    """
    Calibre的OPDS同步插件
    """

    name = "OPDS Sync"
    description = "从OPDS服务器同步书籍"
    supported_platforms = ["windows", "osx", "linux"]
    author = "b1xcy"
    version = (1, 0, 0)
    minimum_calibre_version = (5, 0, 0)

    #: 这个字段定义了包含所有实际代码的GUI插件类
    #: 格式为 module_path:class_name
    #: 指定的类必须在指定的模块中定义
    actual_plugin = "calibre_plugins.opds_sync.ui:InterfacePlugin"

    def is_customizable(self):
        """
        这个方法必须返回True才能通过首选项->插件启用自定义
        """
        return True

    def config_widget(self):
        """
        在插件中实现此方法和:meth:`save_settings`以使用自定义配置对话框。

        如果实现了此方法，则必须返回一个QWidget。该widget可以有一个可选的validate()方法，
        该方法不接受任何参数，并在用户点击确定后立即调用。
        只有当该方法返回True时，才会应用更改。

        如果由于某种原因您此时无法执行配置，则返回两个字符串的元组（消息，详细信息），
        这些将作为警告对话框显示给用户，并且该过程将被中止。
        """
        from calibre_plugins.opds_sync.config import ConfigWidget

        return ConfigWidget()

    def save_settings(self, config_widget):
        """
        使用config_widget保存用户指定的设置。

        :param config_widget: :meth:`config_widget`返回的widget。
        """
        config_widget.save_settings()

        # 配置保存后，发送信号通知插件重新加载配置
        # Calibre会自动处理配置变化，不需要额外的信号处理
        # 当用户再次打开插件时，会使用新的配置
