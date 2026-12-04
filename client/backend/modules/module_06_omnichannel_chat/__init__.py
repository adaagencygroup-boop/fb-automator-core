from modules.module_06_omnichannel_chat.routers import router, all_routers
from modules.module_06_omnichannel_chat.queue_worker import start_queue_worker
__all__ = ["ChatSyncWorker", "router", "all_routers", "start_queue_worker"]
def __getattr__(name: str):
  if name == "ChatSyncWorker":
    from modules.module_06_omnichannel_chat.worker import ChatSyncWorker
    return ChatSyncWorker
  raise AttributeError(name)