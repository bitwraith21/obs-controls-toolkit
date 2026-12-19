// Build with build_mac.py. The app only launches the verified, bundled payload.
package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

var digest string

func run() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	name := filepath.Join(filepath.Dir(exe), "..", "Resources", "Toolkit.tar.gz")
	archive, err := os.Open(name)
	if err != nil {
		return err
	}
	defer archive.Close()
	hash := sha256.New()
	if _, err := io.Copy(hash, archive); err != nil {
		return err
	}
	if fmt.Sprintf("%x", hash.Sum(nil)) != digest {
		return fmt.Errorf("The installation files are incomplete or damaged. Download the ZIP again.")
	}
	if _, err := archive.Seek(0, io.SeekStart); err != nil {
		return err
	}
	stage, err := os.MkdirTemp("", "obs-toolkit-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(stage)
	unpack := exec.Command("/usr/bin/tar", "-xzf", "-", "-C", stage)
	unpack.Stdin = archive
	if out, err := unpack.CombinedOutput(); err != nil {
		return fmt.Errorf("Could not unpack the Toolkit (%v). %s", err, out)
	}
	cmd := exec.Command(filepath.Join(stage, ".venv/bin/python"), "-I", "-B", filepath.Join(stage, "mac_setup.py"))
	cmd.Dir = stage
	if out, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("Setup could not finish (%v).\n%s", err, strings.TrimSpace(string(out)))
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		exec.Command("/usr/bin/osascript", "-e",
			"on run argv\nactivate\ndisplay alert \"OBS Control Toolkit\" message (item 1 of argv) as critical\nend run",
			err.Error()).Run()
		os.Exit(1)
	}
}
