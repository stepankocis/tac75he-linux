PREFIX ?= $(HOME)/.local
VENV = $(PREFIX)/share/tac75he/venv

install:
	python3 -m venv --system-site-packages $(VENV)
	$(VENV)/bin/pip install --quiet --force-reinstall .
	install -d $(PREFIX)/bin $(PREFIX)/share/applications
	ln -sf $(VENV)/bin/tac75he $(PREFIX)/bin/tac75he
	sed 's|@BIN@|$(PREFIX)/bin/tac75he|' tac75he.desktop.in > $(PREFIX)/share/applications/tac75he.desktop

udev:
	sudo install -m 644 udev/70-tac75he.rules /etc/udev/rules.d/
	sudo udevadm control --reload
	sudo udevadm trigger --subsystem-match=hidraw --action=change

udev-gamepad:
	sudo install -m 644 udev/70-tac75he-uinput.rules /etc/udev/rules.d/
	sudo udevadm control --reload
	sudo modprobe uinput
	sudo udevadm trigger --name-match=uinput --action=change

uninstall:
	rm -rf $(VENV)
	rm -f $(PREFIX)/bin/tac75he $(PREFIX)/share/applications/tac75he.desktop

test:
	python3 -m pytest -q

screenshots:
	python3 tests/screenshots.py

.PHONY: install udev udev-gamepad uninstall test screenshots
