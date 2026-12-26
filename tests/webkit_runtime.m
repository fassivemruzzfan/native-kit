// Only built into a temporary acceptance-test executable. No release ABI or user profiles.
#import "../runtime/native/tab.h"
#import <CoreGraphics/CGSession.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern uint64_t bnk_host_perform(const void *, size_t, const void *, size_t,
                                 const void *, size_t, const void *, size_t);
extern uint64_t bnk_host_read(void *, size_t);
extern uint64_t bnk_host_view(const void *, size_t);

static void Check(BOOL ok, NSString *reason) {
    if (!ok) { fprintf(stderr,"WebKit control: %s\n", reason.UTF8String); exit(1); }
}

static Object Call(NSString *name, Object args) {
    NSData *body = [NSJSONSerialization dataWithJSONObject:args options:0 error:NULL];
    uint64_t n = bnk_host_perform("web",3,name.UTF8String,strlen(name.UTF8String),body.bytes,body.length,"",0);
    Check(n > 0 && n < 1048576,@"Missing or oversize native response");
    NSMutableData *out = [NSMutableData dataWithLength:(NSUInteger)n];
    Check(bnk_host_read(out.mutableBytes,out.length) == n,@"Response slot changed");
    id parsed = [NSJSONSerialization JSONObjectWithData:out options:0 error:NULL];
    Check([parsed isKindOfClass:NSDictionary.class],@"Non-object native response");
    Check(parsed[@"error"] == nil,[NSString stringWithFormat:@"%@: %@",name,parsed[@"error"]]);
    return parsed;
}

static void Session(void) {
    NSDictionary *q = CFBridgingRelease(CGSessionCopyCurrentDictionary());
    Check(q != nil && [q[(__bridge id)kCGSessionLoginDoneKey] boolValue] &&
          [q[(__bridge id)kCGSessionOnConsoleKey] boolValue] &&
          [q[(__bridge id)kCGSessionUserIDKey] isEqual:@(geteuid())],
          @"Use the logged-in user's Quartz console session, not a headless service.");
    Check(NSScreen.screens.count != 0,@"No display available to this Quartz session");
}

static void OwnedWindow(WKWebView *web) {
    NSWindow *w = web.window;
    Check(w && w.windowNumber > 0 && w.alphaValue == 0 && w.ignoresMouseEvents && !w.isKeyWindow,
          @"Runtime did not create a transparent, non-key, mouse-ignoring window");
    Check(!NSRunningApplication.currentApplication.active,@"Hidden WebKit control took focus");
    // Ask about this window only; never capture or enumerate other apps' windows.
    // This API expects raw CGWindowID values, not NSNumbers or other CF objects.
    const void *wid = (const void *)(uintptr_t)(CGWindowID)w.windowNumber;
    CFArrayRef ids = CFArrayCreate(kCFAllocatorDefault,&wid,1,NULL);
    Check(ids != NULL,@"Cannot describe this window");
    NSArray *rows = CFBridgingRelease(CGWindowListCreateDescriptionFromArray(ids));
    CFRelease(ids);
    Check(rows.count == 1,@"WindowServer could not identify our one ordered test window");
    for (NSDictionary *row in rows) {
        Check([row[(__bridge id)kCGWindowNumber] unsignedIntValue] == (CGWindowID)w.windowNumber &&
              [row[(__bridge id)kCGWindowOwnerPID] intValue] == getpid(),@"Unexpected window metadata");
        if ([row[(__bridge id)kCGWindowIsOnscreen] boolValue])
            Check(row[(__bridge id)kCGWindowAlpha] && [row[(__bridge id)kCGWindowAlpha] doubleValue] == 0,
                  @"Test window was visibly on screen");
    }
}

static void Remove(NSString *profile) {
    NSUUID *uuid = [[NSUUID alloc] initWithUUIDString:profile];
    Check(uuid != nil,@"Invalid fixture UUID");
    // Each remover is a new process. On Sonoma, the static deletion API can
    // dispatch its completion to an uninitialized WebKit main run loop. Creating
    // a configuration initializes WebKit; do not create a view or open a profile.
    WKWebViewConfiguration *bootstrap = [WKWebViewConfiguration new];
    bootstrap.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    Check(bootstrap.websiteDataStore && !bootstrap.websiteDataStore.persistent,@"Expected isolated WebKit configuration");
    __block BOOL finished = NO;
    __block NSError *problem = nil;
    [WKWebsiteDataStore removeDataStoreForIdentifier:uuid completionHandler:^(NSError *error) {
        problem = error; finished = YES;
    }];
    double deadline = NSProcessInfo.processInfo.systemUptime + 10;
    while (!finished && NSProcessInfo.processInfo.systemUptime < deadline) Pump();
    Check(finished && !problem,problem.localizedDescription ?: @"Timed out removing test store");
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        Check(argc >= 2,@"Missing phase");
        NSString *phase = @(argv[1]);
        Session();
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        if ([phase isEqual:@"session"]) {
            Check(argc == 2,@"Unexpected session arguments");
        } else if ([phase isEqual:@"remove"]) {
            Check(argc == 3,@"Expected one test-created profile");
            Remove(@(argv[2]));
        } else {
            Check(argc == 6 && [@[@"write",@"read",@"other",@"ephemeral",@"after-remove"] containsObject:phase],@"Invalid phase");
            NSString *address = @(argv[2]), *profile = @(argv[3]), *token = @(argv[4]);
            NSURL *url = [NSURL URLWithString:address];
            Check([url.scheme isEqual:@"http"] && [url.host isEqual:@"127.0.0.1"] && url.port &&
                  [url.path isEqual:@"/fixture"] && !url.user && !url.password,@"Only the local fixture is allowed");
            NSUUID *nonce = [[NSUUID alloc] initWithUUIDString:token];
            Check(nonce != nil,@"Invalid generated marker");
            NSMutableDictionary *args = [@{@"url":address,@"offscreen":@YES,@"lockOrigin":@YES,
                                            @"width":@192,@"height":@128,@"timeoutMs":@12000} mutableCopy];
            if (![phase isEqual:@"ephemeral"]) {
                Check([[NSUUID alloc] initWithUUIDString:profile] != nil,@"Expected a fresh named test store");
                args[@"profile"] = profile;
            }
            Object opened = Call(@"preview_open",args);
            Check([opened[@"url"] isEqual:address] && [opened[@"visible"] isEqual:@NO] &&
                  [opened[@"offscreen"] isEqual:@YES],@"Unexpected tab state");
            WKWebView *web = (__bridge WKWebView *)(void *)(uintptr_t)bnk_host_view("default",7);
            Check([web isKindOfClass:WKWebView.class],@"No live native view through the bridge");
            OwnedWindow(web);
            BOOL write = [phase isEqual:@"write"];
            NSString *expr = [NSString stringWithFormat:@"window.fixture(%@,'%@')",write ? @"true" : @"false",nonce.UUIDString];
            id value = Call(@"preview_evaluate",@{@"expression":expr,@"timeoutMs":@12000})[@"value"];
            if ([phase isEqual:@"read"]) Check([value isEqual:nonce.UUIDString],@"Persistent marker lost across restarts");
            else if ([phase isEqual:@"after-remove"]) Check(value == NSNull.null,@"Removed profile retained the old marker");
            else Check(value == NSNull.null,@"New or ephemeral store already contained the marker");
            if (write) {
                NSString *out = @(argv[5]);
                Check([Call(@"preview_capture",@{@"output":out,@"timeoutMs":@12000})[@"screenshotPath"] isEqual:out],
                      @"Could not save the local fixture screenshot");
            }
            OwnedWindow(web);
            Check([Call(@"preview_close",@{})[@"closed"] isEqual:@"default"] && !bnk_host_view("default",7),
                  @"Closing the tab left a native view in the bridge");
        }
        NSDictionary *receipt = @{@"phase":phase,@"ok":@YES,@"webkit":
            [NSBundle bundleForClass:WKWebView.class].infoDictionary[@"CFBundleVersion"] ?: @""};
        NSData *bytes = [NSJSONSerialization dataWithJSONObject:receipt options:0 error:NULL];
        fwrite(bytes.bytes,1,bytes.length,stdout); putchar('\n'); return 0;
    }
}
