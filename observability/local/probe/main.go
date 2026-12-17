// Lightweight readiness probe for local bind-mounted builds on Docker Desktop.
package main

import (
	"fmt"
	"net/http"
	"os"
	"strconv"
	"time"
)

func ready(port string) error {
	number, err := strconv.ParseUint(port, 10, 16)
	if err != nil || number == 0 {
		return fmt.Errorf("invalid readiness port")
	}
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := client.Get("http://127.0.0.1:" + port + "/ready")
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode < 200 || res.StatusCode >= 300 {
		return fmt.Errorf("readiness: %s", res.Status)
	}
	return nil
}
func main() {
	if len(os.Args) != 2 {
		os.Exit(2)
	}
	if err := ready(os.Args[1]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
