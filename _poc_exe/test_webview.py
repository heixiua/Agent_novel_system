"""最小 pywebview 开窗测试：验证 WebView2 运行时可用。"""
import webview

if __name__ == "__main__":
    print("[webview] opening test window")
    webview.create_window("POC 测试", "http://127.0.0.1:8790/api/health", width=800, height=600)
    webview.start()
    print("[webview] closed")
