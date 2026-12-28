import argparse
import os


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    if args.worker:
        from aceagent.llm import Model
        from aceagent.service import run
        from aceagent.store import REPLAYS, Store

        store = Store(os.environ.pop("ACE_WORKSPACE", None))
        key = args.worker
        if key in REPLAYS:
            raise ValueError("只读示例")
        folder = store.folder(key)
        if not folder.is_dir():
            raise ValueError("未知实验")
        try:
            state = store.read(key)
            endpoint, name = state["provider"]
            model = Model(
                endpoint, name, os.environ.pop("ACE_SESSION", ""), **state.get("model_options", {})
            )
            run(
                store,
                key,
                model,
                os.environ.pop("ACE_ANSWER", ""),
                recovery=os.environ.pop("ACE_RECOVERY", ""),
                reference_ids=tuple(filter(None, os.environ.pop("ACE_REFERENCE_IDS", "").split(","))),
            )
            return 0
        except Exception as exc:
            (folder / "error.txt").write_text(str(exc)[:240], encoding="utf8")
            return 1
    if args.smoke_test:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from aceagent.ui.app import launch

    return launch(args.smoke_test)


if __name__ == "__main__":
    raise SystemExit(main())
