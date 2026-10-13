import os
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1:
        # exe fenêtré : pas de console, print() échouerait sans redirection
        if sys.stdout is None:
            sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
        from capteurs2excel.__main__ import main as cli
        sys.exit(cli())
    from capteurs2excel.gui import main
    main()
