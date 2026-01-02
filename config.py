# -*- coding: utf-8 -*-
from PyQt5.Qt import (
    QCheckBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from calibre.utils.config import JSONConfig

# This is where all preferences for this plugin will be stored
prefs = JSONConfig("plugins/opds_sync")

# Set defaults
prefs.defaults["opds_url"] = ""
prefs.defaults["all_books_url"] = ""
prefs.defaults["username"] = ""
prefs.defaults["password"] = ""
prefs.defaults["save_password"] = True
prefs.defaults["enable_debug"] = False  # Whether to show debug window
prefs.defaults["session_cookies"] = {}  # Dictionary to store session cookies


class ConfigWidget(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        self.layout = QGridLayout(self)

        # OPDS URL
        self.layout.addWidget(QLabel("OPDS 地址:", self), 0, 0)
        self.opds_url_edit = QLineEdit(self)

        # 修复：确保获取的是字符串而不是列表
        opds_url = prefs.get("opds_url", "")
        if isinstance(opds_url, list):
            # 如果是列表，取第一个元素或空字符串
            opds_url = opds_url[0] if opds_url else ""

        self.opds_url_edit.setText(str(opds_url))
        self.layout.addWidget(self.opds_url_edit, 0, 1, 1, 2)

        # All Books URL
        self.layout.addWidget(QLabel("All books地址:", self), 1, 0)
        self.all_books_url_edit = QLineEdit(self)

        # 修复：确保获取的是字符串而不是列表
        all_books_url = prefs.get("all_books_url", "")
        if isinstance(all_books_url, list):
            # 如果是列表，取第一个元素或空字符串
            all_books_url = all_books_url[0] if all_books_url else ""

        self.all_books_url_edit.setText(str(all_books_url))
        self.layout.addWidget(self.all_books_url_edit, 1, 1, 1, 2)

        # Username
        self.layout.addWidget(QLabel("用户名:", self), 2, 0)
        self.username_edit = QLineEdit(self)

        username = prefs.get("username", "")
        if isinstance(username, list):
            username = username[0] if username else ""

        self.username_edit.setText(str(username))
        self.layout.addWidget(self.username_edit, 2, 1, 1, 2)

        # Password
        self.layout.addWidget(QLabel("密码:", self), 3, 0)
        self.password_edit = QLineEdit(self)

        password = prefs.get("password", "")
        if isinstance(password, list):
            password = password[0] if password else ""

        self.password_edit.setText(str(password))
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.layout.addWidget(self.password_edit, 3, 1, 1, 2)

        # Save password checkbox
        self.save_password_check = QCheckBox("保存密码", self)
        save_password = prefs.get("save_password", False)
        if isinstance(save_password, list):
            save_password = save_password[0] if save_password else False

        self.save_password_check.setChecked(bool(save_password))
        self.layout.addWidget(self.save_password_check, 4, 0, 1, 3)

        # Enable debug checkbox
        self.enable_debug_check = QCheckBox("启用调试窗口", self)
        enable_debug = prefs.get("enable_debug", True)
        if isinstance(enable_debug, list):
            enable_debug = enable_debug[0] if enable_debug else True

        self.enable_debug_check.setChecked(bool(enable_debug))
        self.layout.addWidget(self.enable_debug_check, 5, 0, 1, 3)

        # Test Connection button
        self.test_btn = QPushButton("测试连接", self)
        self.test_btn.clicked.connect(self.test_connection)
        self.layout.addWidget(self.test_btn, 6, 0)

        # Test result label
        self.test_result = QLabel("", self)
        self.layout.addWidget(self.test_result, 6, 1, 1, 2)

        # Spacer
        self.layout.setRowStretch(7, 1)

    def test_connection(self):
        """测试连接到OPDS服务器"""
        url = self.opds_url_edit.text().strip()
        username = self.username_edit.text().strip()
        password = self.password_edit.text()

        if not url:
            self.test_result.setText("请输入OPDS地址")
            self.test_result.setStyleSheet("color: red")
            return

        try:
            # 在这里导入以避免循环导入
            from .opds_client import OPDSClient

            client = OPDSClient(url, username, password)

            # 尝试获取目录
            catalogs = client.get_catalogs()
            if catalogs:
                self.test_result.setText(f"✓ 连接成功！找到 {len(catalogs)} 个目录")
                self.test_result.setStyleSheet("color: green")
            else:
                self.test_result.setText("✓ 连接成功但未找到目录")
                self.test_result.setStyleSheet("color: orange")

        except Exception as e:
            self.test_result.setText(f"✗ 连接失败: {str(e)}")
            self.test_result.setStyleSheet("color: red")

    def save_settings(self):
        """保存配置到文件"""
        # 确保保存的是字符串而不是列表
        prefs["opds_url"] = self.opds_url_edit.text().strip()
        prefs["all_books_url"] = self.all_books_url_edit.text().strip()
        prefs["username"] = self.username_edit.text().strip()
        prefs["save_password"] = self.save_password_check.isChecked()
        prefs["enable_debug"] = self.enable_debug_check.isChecked()

        # 只有在勾选时才保存密码
        if self.save_password_check.isChecked():
            prefs["password"] = self.password_edit.text()
        else:
            prefs["password"] = ""
