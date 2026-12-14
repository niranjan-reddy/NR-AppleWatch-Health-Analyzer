import sys

from healthdesk.__main__ import main


if __name__ == "__main__":
    if sys.argv[1:] == ["--manage-uninstall"]:
        from healthdesk.maintenance import main as maintenance_main
        raise SystemExit(maintenance_main())
    main()
