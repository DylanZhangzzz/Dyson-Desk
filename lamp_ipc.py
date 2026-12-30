"""Current-user Windows named pipe. Only small, validated lamp commands cross it."""

import json
import time

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from lamp_actions import DEMO, plan
from ui_language import tr

CHANNEL = "DeskLightTray-light-v1"
LIMIT = 4096


def encode(data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"


class Server(QLocalServer):
    def __init__(self, owner, handler, channel=CHANNEL):
        super().__init__(owner)
        self.handler = handler
        self.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.newConnection.connect(self.accept_requests)
        if not self.listen(channel):
            raise RuntimeError(
                tr("无法启动本地台灯指令服务。", "Could not start the local lamp command service.")
            )

    def accept_requests(self):
        while self.hasPendingConnections():
            self.listen_once(self.nextPendingConnection())

    def listen_once(self, connection):
        connection.setReadBufferSize(LIMIT)
        connection.disconnected.connect(connection.deleteLater)
        timer = QTimer(connection)
        timer.setSingleShot(True)
        timer.timeout.connect(connection.abort)
        timer.start(3000)
        received = False

        def respond(result):
            try:
                if connection.state() == QLocalSocket.LocalSocketState.ConnectedState:
                    connection.write(encode(result))
                    connection.flush()
                    connection.disconnectFromServer()
            except RuntimeError:
                pass  # The caller exited while BLE was in progress.

        def read():
            nonlocal received
            if received or not (connection.canReadLine() or connection.bytesAvailable() >= LIMIT):
                return
            received = True
            timer.stop()
            try:
                if not connection.canReadLine():
                    raise ValueError
                args = json.loads(bytes(connection.readLine()).decode("ascii"))
                plan(args, DEMO)
            except (ValueError, RecursionError):
                respond({"ok": False, "error": tr("台灯指令无效。", "The lamp command is invalid.")})
                return
            self.handler(args, respond)

        connection.readyRead.connect(read)
        read()


def send(args, channel=CHANNEL, wait_seconds=85):
    """None means there is no server. Never fall back after writing anything."""
    socket = QLocalSocket()
    socket.connectToServer(channel)
    if not socket.waitForConnected(500):
        if socket.error() == QLocalSocket.LocalSocketError.ServerNotFoundError:
            return None
        raise RuntimeError(
            tr(
                "无法连接本机托盘，请检查运行状态。",
                "Could not connect to the local tray. Check that it is running.",
            )
        )
    socket.setReadBufferSize(LIMIT)
    socket.write(encode(args))
    socket.flush()
    deadline = time.monotonic() + wait_seconds
    while not socket.canReadLine():
        remain = int(1000 * (deadline - time.monotonic()))
        if remain <= 0 or not socket.waitForReadyRead(remain):
            if socket.canReadLine():
                break
            raise RuntimeError(
                tr(
                    "没有收到确认，请查询状态，勿重复调节。",
                    "No confirmation was received. Check the state and do not repeat the adjustment.",
                )
            )
    return json.loads(bytes(socket.readLine()).decode("ascii"))
