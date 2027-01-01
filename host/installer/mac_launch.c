/* Keep TraKoRi.app as the running Mac program and start the office window. */
#include <mach-o/dyld.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    setenv("TRAKORI_FROM_APP", "1", 1);
    unsetenv("TRAKORI_DATA_DIR");
    if (chdir("/Library/Application Support/TraKoRi/Host") != 0) {
        return 1;
    }
    pid_t pid = fork();
    if (pid < 0) {
        return 1;
    }
    if (pid == 0) {
        execl(
            "/Library/Application Support/TraKoRi/Host/.venv/bin/python",
            "TraKoRi",
            "-m",
            "trakori",
            "--window",
            (char *)NULL
        );
        _exit(127);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) {
        return 1;
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
