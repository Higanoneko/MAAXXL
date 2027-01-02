"""Custom 动作主动取图。每次只挂一个请求，失败的任务不能读取旧缓存。"""

from time import monotonic, sleep


def fresh_frames(context):
    """在十秒内按需给出最多三张新图。调用方取得可信读数或发现冲突时立即结束。"""
    tasker = context.tasker
    controller = tasker.controller
    deadline = monotonic() + 10
    for attempt in range(3):
        if attempt:
            sleep(0.12)
        if tasker.stopping or monotonic() >= deadline:
            return
        try:
            job = controller.post_screencap()
            status = job.status
            while not status.done:
                if tasker.stopping or monotonic() >= deadline:
                    return
                sleep(0.05)
                status = job.status
        except RuntimeError:
            # 无法获知在途请求的状态时，不继续向控制器排队。
            return
        if status.cancelled or tasker.stopping or monotonic() >= deadline:
            return
        if not status.succeeded:
            continue
        try:
            image = job.get()
        except RuntimeError:
            continue
        if image is not None and len(image) and monotonic() < deadline:
            yield image
