// White-box tests in a separate executable: the production library exposes no
// switch to inject failures. The software test calls the actual encoder.
#import "../runtime/native/transcode.m"
#include <errno.h>
#include <stdio.h>
#include <sys/sysctl.h>
#include <stdlib.h>
#include <string.h>

static void Check(BOOL ok, NSString *why) {
    if (!ok) { fprintf(stderr,"media fallback: %s\n",why.UTF8String); exit(1); }
}

static void Put(NSURL *url, NSString *content) {
    NSError *error = nil;
    Check([content writeToURL:url atomically:NO encoding:NSUTF8StringEncoding error:&error],
          error.localizedDescription ?: @"Cannot write fixture");
}

static Object Args(NSURL *dir, NSString *name) {
    return @{@"output":[dir URLByAppendingPathComponent:name].path, @"codec":@"h264"};
}

static void ValidatePolicy(NSURL *dir) {
    NSString *require = (__bridge NSString *)kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder;
    NSString *enable = (__bridge NSString *)kVTVideoEncoderSpecification_EnableHardwareAcceleratedVideoEncoder;
    NSString *speed = (__bridge NSString *)kVTCompressionPropertyKey_PrioritizeEncodingSpeedOverQuality;
    for (NSNumber *hw in @[@YES,@NO]) for (NSNumber *fast in @[@YES,@NO]) {
        NSDictionary *settings = VideoSettings(@{@"codec":@"hevc",@"preferSpeed":fast,@"bitrate":@234567},CGSizeMake(64,32),hw.boolValue);
        Check([settings[AVVideoEncoderSpecificationKey] isEqual:(hw.boolValue ? @{require:@YES} : @{enable:@NO})],@"Ambiguous encoder selection");
        NSDictionary *compression = settings[AVVideoCompressionPropertiesKey];
        Check([compression[AVVideoAverageBitRateKey] isEqual:@234567],@"Lost bitrate");
        Check(hw.boolValue && fast.boolValue ? [compression[speed] isEqual:@YES] : compression[speed] == nil,@"Wrong optional speed hint");
    }

    Object args = Args(dir,@"policy.mp4");
    NSURL *out = [NSURL fileURLWithPath:args[@"output"]];
    NSFileManager *fm = NSFileManager.defaultManager;
    __block int calls = 0;
    Object result = WriteTranscode(args,YES,^NSString *(NSURL *temp, BOOL hw) {
        calls++;
        Check(hw,@"Unexpected software attempt");
        Put(temp,@"hardware bytes");
        return nil;
    });
    Check(calls==1 && [result[@"hardware"] isEqual:@YES],result.description);
    NSString *(^contents)(void) = ^NSString *(void) { return [NSString stringWithContentsOfURL:out encoding:NSUTF8StringEncoding error:NULL]; };
    Check([contents() isEqual:@"hardware bytes"],@"Did not publish hardware output");

    calls = 0;
    EncodeAttempt unexpected = ^NSString *(NSURL *temp, BOOL hw) { (void)temp; (void)hw; calls++; return @"Unexpected attempt"; };
    Check(WriteTranscode(args,YES,unexpected)[@"error"] && !calls && [contents() isEqual:@"hardware bytes"],@"Replaced existing output");
    Check([fm removeItemAtURL:out error:NULL],@"Cannot clear fixture");
    Check(WriteTranscode(@{@"output":out.path,@"codec":@"invalid"},YES,unexpected)[@"error"] && !calls,@"Retried invalid codec");
    Check(WriteTranscode(@{@"output":out.path,@"codec":@"h264",@"bitrate":@1},YES,unexpected)[@"error"] && !calls,@"Retried invalid bitrate");

    for (NSNumber *throws in @[@NO,@YES]) {
        calls = 0;
        __block NSURL *first = nil;
        result = WriteTranscode(args,YES,^NSString *(NSURL *temp, BOOL hw) {
            calls++;
            Check(![fm fileExistsAtPath:out.path],@"Published before encoding finished");
            if (hw) {
                first = temp;
                Put(temp,@"partial");
                if (throws.boolValue) [NSException raise:@"TestEncoder" format:@"Unsupported setting"];
                return @"Unsupported setting";
            }
            Check(first && ![temp.path isEqual:first.path] && ![fm fileExistsAtPath:first.path],@"Software reused or raced the failed file");
            Put(temp,@"software bytes");
            return nil;
        });
        Check(calls==2 && [result[@"hardware"] isEqual:@NO] && [contents() isEqual:@"software bytes"],result.description);
        Check([fm removeItemAtURL:out error:NULL],@"Cannot clear fixture");
    }

    for (NSNumber *retry in @[@YES,@NO]) {
        calls = 0;
        result = WriteTranscode(args,retry.boolValue,^NSString *(NSURL *temp, BOOL hw) {
            calls++;
            Put(temp,@"partial");
            if (!hw) [NSException raise:@"TestEncoder" format:@"software rejected"];
            return @"hardware rejected";
        });
        NSString *reason = result[@"error"];
        Check(calls==(retry.boolValue ? 2 : 1) && [reason containsString:@"hardware rejected"],result.description);
        Check([reason containsString:@"software rejected"] == retry.boolValue,result.description);
        Check(![fm fileExistsAtPath:out.path],@"Published partial file after failure");
    }

    calls = 0;
    result = WriteTranscode(args,YES,^NSString *(NSURL *temp, BOOL hw) {
        (void)hw; calls++;
        Put(temp,@"ours");
        Put(out,@"competitor"); // destination appeared after the existence check
        return nil;
    });
    Check(calls==1 && result[@"error"] && [contents() isEqual:@"competitor"],@"Overwrote a raced destination or retried publication");
    Check([fm removeItemAtURL:out error:NULL],@"Cannot clear fixture");
    NSArray *files = [fm contentsOfDirectoryAtPath:dir.path error:NULL];
    Check(files && files.count==0,@"Leaked attempt files");
}

#if defined(__x86_64__)
static void CheckSoftware(NSURL *dir, NSURL *clip) {
    AVURLAsset *asset = [AVURLAsset URLAssetWithURL:clip options:nil];
    __block AVAssetTrack *video = nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [asset loadTracksWithMediaType:AVMediaTypeVideo completionHandler:^(NSArray *tracks,NSError *error) {
        if (!error) video = tracks.firstObject;
        dispatch_semaphore_signal(done);
    }];
    Check(dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,15*NSEC_PER_SEC))==0 && video,@"Could not load video track");
    for (NSString *codec in @[@"h264",@"hevc"]) {
        NSString *out = [dir URLByAppendingPathComponent:[codec stringByAppendingPathExtension:@"mp4"]].path;
        Object args = @{@"output":out,@"codec":codec,@"preferSpeed":@YES,@"bitrate":@350000};
        __block int calls = 0;
        Object result = WriteTranscode(args,YES,^NSString *(NSURL *temp, BOOL hw) {
            calls++;
            if (hw) return @"Deliberately denied; exercise real software encoder";
            return Encode(asset,video,nil,args,temp,hw);
        });
        Check(calls==2 && [result[@"hardware"] isEqual:@NO] && [result[@"codec"] isEqual:codec],result.description);
    }
}
#endif

int main(int argc, char **argv) {
    @autoreleasepool {
        Check(argc==3 || (argc==4 && !strcmp(argv[3],"--require-native-intel")),@"Expected fixture and output directory");
        BOOL requireIntel = argc==4;
#if defined(__x86_64__)
        int translated = 0;
        size_t size = sizeof translated;
        int rc = sysctlbyname("sysctl.proc_translated",&translated,&size,NULL,0);
        Check(!rc || errno==ENOENT,@"Cannot determine whether driver is translated");
        Check(!requireIntel || !translated,@"Rosetta is not native Intel validation");
#else
        Check(!requireIntel,@"The native Intel gate requires an x86_64 Mac");
#endif
        NSURL *dir = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[2]] isDirectory:YES];
        ValidatePolicy(dir);
#if defined(__x86_64__)
        CheckSoftware(dir,[NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]]);
        puts(translated ? "x86_64-rosetta" : "x86_64");
#else
        puts("policy-only");
#endif
    }
    return 0;
}
