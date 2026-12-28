/* The program inside AETHRON.app. It starts AETHRON's Python and waits for it.
 *
 * macOS gives the microphone, the camera and the control of other programs to the program that started the others.
 * With a shell script that would be /bin/bash, which macOS refuses in silence. With this program it is AETHRON,
 * so the Mac asks the user and lists AETHRON under Privacy & Security.
 *
 * It reads Contents/Resources/launch: the folder, the Python and the script, one on each line.
 * Build (any system):  pip install ziglang && python packaging/make_launcher.py   ->  aethron/mac_launcher */
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child;

static void pass_on(int sig) { if (child > 0) kill(child, sig); }

int main(int argc, char **argv) {
    char exe[PATH_MAX], real[PATH_MAX], conf[PATH_MAX], line[3][PATH_MAX];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) || !realpath(exe, real)) return 1;
    char *cut = strstr(real, "/Contents/MacOS/");
    if (!cut) return 1;
    *cut = 0;
    if (snprintf(conf, sizeof conf, "%s/Contents/Resources/launch", real) >= (int)sizeof conf) return 1;
    FILE *f = fopen(conf, "r");
    if (!f) return 1;
    for (int i = 0; i < 3; i++) {
        if (!fgets(line[i], PATH_MAX, f)) return 1;
        line[i][strcspn(line[i], "\n")] = 0;
    }
    fclose(f);
    if (chdir(line[0])) return 1;
    char **args = calloc((size_t)argc + 3, sizeof *args);
    if (!args) return 1;
    int n = 0;
    args[n++] = line[1];
    args[n++] = line[2];
    for (int i = 1; i < argc; i++) if (strncmp(argv[i], "-psn", 4)) args[n++] = argv[i];
    if (posix_spawn(&child, line[1], NULL, NULL, args, environ)) return 1;
    signal(SIGTERM, pass_on);
    signal(SIGINT, pass_on);
    int status = 0;
    while (waitpid(child, &status, 0) < 0) if (kill(child, 0)) return 1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
