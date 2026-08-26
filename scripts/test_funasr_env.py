def main() -> int:
    try:
        import funasr
        from funasr import AutoModel

        assert AutoModel is not None
        print(f"FunASR version: {funasr.__version__}")
        print("AutoModel import: PASS")
        print("FunASR import: PASS")
        return 0
    except Exception as exc:
        print(f"FunASR import: FAIL - {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
