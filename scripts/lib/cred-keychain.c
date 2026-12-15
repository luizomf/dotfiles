// cred-keychain: cred's door to the macOS login Keychain.
//
// Why a helper: an item that /usr/bin/security created trusts security, so
// `security find-generic-password -w` prints it without asking. An item this
// signed helper creates trusts only this exact build (for a self-signed
// program the item's partition list names its code hash), so `security -w`
// raises a password dialog instead of printing (answer it with Deny), and a
// rebuilt helper is refused too. Build it once per Mac and leave it alone:
// `cred setup` does that, and keeps the build it installed.
//
// It has no command that prints a value. `run` hands values to one command's
// environment, which is what cred run promised all along. It answers any
// program of this user (cred is a shell script, so there's no signature to
// check): this guards against accidents, not against someone at the keyboard.
//
// usage: cred-keychain has NAME
//        cred-keychain set NAME            value on stdin (replaces)
//        cred-keychain del NAME
//        cred-keychain run VAR=NAME... -- COMMAND [ARGS...]
// Item: login Keychain, generic password, service "cred:NAME", account
// $USER. Exit: 0 ok, 44 not stored, 2 usage, 1 anything else (stderr says
// what, never a value); run's exit is the command's. It never raises a
// Keychain dialog.
//
// SecKeychain* calls are deprecated but are the file-based Keychain's API;
// the data-protection Keychain needs entitlements a self-signed program
// cannot have.

#include <CoreFoundation/CoreFoundation.h>
#include <Security/Security.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define NOT_STORED 44
#define MAX_VALUE 65536
#define MAX_RUN 64

static const char *prog = "cred-keychain";

static int usage(void) {
  fprintf(stderr, "usage: %s has|set|del NAME\n       %s run VAR=NAME... -- COMMAND [ARGS...]\n", prog, prog);
  return 2;
}

static int fail(const char *service, OSStatus st) {
  char msg[256] = "";
  CFStringRef s = SecCopyErrorMessageString(st, NULL);
  if (s) {
    CFStringGetCString(s, msg, sizeof msg, kCFStringEncodingUTF8);
    CFRelease(s);
  }
  fprintf(stderr, "%s: %s: %s (%d)\n", prog, service, msg, (int)st);
  if (st == errSecInteractionNotAllowed)
    fprintf(stderr, "%s: the login Keychain is locked here (an SSH session?); run it from the Mac's GUI session\n", prog);
  else if (st == errSecAuthFailed || st == errSecInvalidOwnerEdit)
    fprintf(stderr, "%s: over SSH this is the Keychain not answering: run it from the GUI session and change nothing. "
                    "Otherwise the item belongs to another program or another build of this helper\n", prog);
  return st == errSecItemNotFound ? NOT_STORED : 1;
}

static CFStringRef cfstr(const char *s) { return CFStringCreateWithCString(NULL, s, kCFStringEncodingUTF8); }

// Same rule as cred's check_name: letters, digits, '.', '_', '-'; up to 64;
// not starting with '.' or '-'.
static int valid_name(const char *n) {
  size_t len = strlen(n);
  if (len == 0 || len > 64 || n[0] == '.' || n[0] == '-') return 0;
  for (const char *p = n; *p; p++)
    if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_' || *p == '-' || *p == '.'))
      return 0;
  return 1;
}

static int valid_var(const char *v, size_t len) {
  if (len == 0 || len > 128) return 0;
  for (size_t i = 0; i < len; i++) {
    char c = v[i];
    int alpha = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
    if (!(alpha || (i > 0 && c >= '0' && c <= '9'))) return 0;
  }
  return 1;
}

static const char *user_name(void) {
  // $USER first: it is what `security -a "$USER"` and cred's list use.
  const char *user = getenv("USER");
  if (!user || !*user) {
    struct passwd *pw = getpwuid(getuid());
    user = pw ? pw->pw_name : "";
  }
  return user;
}

// query builds the item's lookup; service receives "cred:NAME".
static CFMutableDictionaryRef query(const char *name, char service[80]) {
  snprintf(service, 80, "cred:%s", name);
  CFMutableDictionaryRef q = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
  CFStringRef svc = cfstr(service), acct = cfstr(user_name());
  CFDictionarySetValue(q, kSecClass, kSecClassGenericPassword);
  CFDictionarySetValue(q, kSecAttrService, svc);
  CFDictionarySetValue(q, kSecAttrAccount, acct);
  CFRelease(svc);
  CFRelease(acct);
  return q;
}

static int cmd_has(const char *name) {
  char service[80];
  CFMutableDictionaryRef q = query(name, service);
  OSStatus st = SecItemCopyMatching(q, NULL);
  CFRelease(q);
  return st == errSecSuccess ? 0 : fail(service, st);
}

static int cmd_del(const char *name) {
  char service[80];
  CFMutableDictionaryRef q = query(name, service);
  OSStatus st = SecItemDelete(q);
  CFRelease(q);
  return st == errSecSuccess ? 0 : fail(service, st);
}

static int cmd_set(const char *name) {
  static unsigned char buf[MAX_VALUE + 1];
  size_t n = fread(buf, 1, sizeof buf, stdin);
  if (ferror(stdin)) {
    fprintf(stderr, "%s: set %s: could not read stdin; nothing stored\n", prog, name);
    return 1;
  }
  if (n == 0 || n > MAX_VALUE) {
    fprintf(stderr, "%s: set %s: the value on stdin is empty or over %d bytes; nothing stored\n", prog, name, MAX_VALUE);
    return 1;
  }
  if (memchr(buf, 0, n)) {
    memset(buf, 0, sizeof buf);
    fprintf(stderr, "%s: set %s: the value holds a NUL byte, which no environment variable can carry; base64-encode it. Nothing stored\n", prog, name);
    return 1;
  }
  CFDataRef data = CFDataCreate(NULL, buf, (CFIndex)n);
  memset(buf, 0, sizeof buf);
  if (!data) {
    fprintf(stderr, "%s: set %s: out of memory; nothing stored\n", prog, name);
    return 1;
  }
  char service[80];
  CFMutableDictionaryRef q = query(name, service);
  // Read first, to learn whose the item is: ours is changed in place (a
  // failed write keeps the old value); none is added; anything else (another
  // program's or another build's item, a locked Keychain) is left alone.
  CFMutableDictionaryRef probe = CFDictionaryCreateMutableCopy(NULL, 0, q);
  CFDictionarySetValue(probe, kSecReturnData, kCFBooleanTrue);
  CFTypeRef had = NULL;
  OSStatus st = SecItemCopyMatching(probe, &had);
  if (had) CFRelease(had);
  CFRelease(probe);
  if (st == errSecSuccess) {
    const void *uk[] = {kSecValueData}, *uv[] = {data};
    CFDictionaryRef change = CFDictionaryCreate(NULL, uk, uv, 1, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    st = change ? SecItemUpdate(q, change) : errSecAllocate;
    if (change) CFRelease(change);
  } else if (st == errSecItemNotFound) {
    CFStringRef label = cfstr(service);
    CFDictionarySetValue(q, kSecValueData, data);
    CFDictionarySetValue(q, kSecAttrLabel, label);
    CFRelease(label);
    st = SecItemAdd(q, NULL);
  } else if (st == errSecAuthFailed) {
    fprintf(stderr, "%s: %s didn't answer; nothing changed. Over SSH this is the locked Keychain, and the item is "
                    "fine: run it from the GUI session and delete nothing. Only if the GUI session says the same does the "
                    "item belong to another build or program; it may hold the only copy, so get the value from its backup "
                    "before removing it\n", prog, service);
    CFRelease(q);
    CFRelease(data);
    return 1;
  }
  CFRelease(q);
  CFRelease(data);
  return st == errSecSuccess ? 0 : fail(service, st);
}

// cmd_run reads every value before it changes anything: one missing or empty
// secret means the command doesn't run.
static int cmd_run(int argc, char **argv) {
  int dash = -1;
  for (int i = 0; i < argc; i++)
    if (!strcmp(argv[i], "--")) {
      dash = i;
      break;
    }
  if (dash < 1 || dash + 1 >= argc || dash > MAX_RUN) return usage();
  char *vars[MAX_RUN];
  CFDataRef values[MAX_RUN];
  for (int i = 0; i < dash; i++) {
    char *eq = strchr(argv[i], '=');
    if (!eq || !valid_var(argv[i], (size_t)(eq - argv[i])) || !valid_name(eq + 1)) {
      fprintf(stderr, "%s: run: each spec is VAR=NAME (not shown)\n", prog);
      return 2;
    }
    *eq = '\0';
    vars[i] = argv[i];
    char service[80];
    CFMutableDictionaryRef q = query(eq + 1, service);
    CFDictionarySetValue(q, kSecReturnData, kCFBooleanTrue);
    CFTypeRef data = NULL;
    OSStatus st = SecItemCopyMatching(q, &data);
    CFRelease(q);
    if (st != errSecSuccess) return fail(service, st);
    CFIndex n = CFDataGetLength(data);
    if (n == 0 || memchr(CFDataGetBytePtr(data), 0, (size_t)n)) {
      fprintf(stderr, "%s: %s is empty or holds a NUL byte; store it again\n", prog, service);
      return 1;
    }
    values[i] = data;
  }
  for (int i = 0; i < dash; i++) {
    CFIndex n = CFDataGetLength(values[i]);
    char *v = malloc((size_t)n + 1);
    if (!v) return 1;
    memcpy(v, CFDataGetBytePtr(values[i]), (size_t)n);
    v[n] = '\0';
    if (setenv(vars[i], v, 1) != 0) {
      fprintf(stderr, "%s: run: could not export %s\n", prog, vars[i]);
      return 1;
    }
    memset(v, 0, (size_t)n);
    free(v);
    CFRelease(values[i]);
  }
  execvp(argv[dash + 1], argv + dash + 1);
  fprintf(stderr, "%s: run: cannot start %s\n", prog, argv[dash + 1]);
  return 127;
}

int main(int argc, char **argv) {
  if (argc < 3) return usage();
  // Refuse; never a dialog. If that can't be set, do nothing at all.
  if (SecKeychainSetUserInteractionAllowed(false) != errSecSuccess) {
    fprintf(stderr, "%s: could not turn Keychain dialogs off; nothing done\n", prog);
    return 1;
  }
  const char *cmd = argv[1];
  if (!strcmp(cmd, "run")) return cmd_run(argc - 2, argv + 2);
  if (argc != 3 || !valid_name(argv[2])) return usage();
  if (!strcmp(cmd, "has")) return cmd_has(argv[2]);
  if (!strcmp(cmd, "set")) return cmd_set(argv[2]);
  if (!strcmp(cmd, "del")) return cmd_del(argv[2]);
  return usage();
}
