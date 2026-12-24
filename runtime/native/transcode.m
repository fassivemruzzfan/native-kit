#import "host.h"
#import <AVFoundation/AVFoundation.h>
#import <VideoToolbox/VideoToolbox.h>
#include <stdbool.h>
#include <unistd.h>

static NSDictionary *VideoSettings(Object args, CGSize size, BOOL hardware) {
    NSMutableDictionary *compression = [@{AVVideoAverageBitRateKey:args[@"bitrate"] ?: @6000000} mutableCopy];
    if (hardware && [args[@"preferSpeed"] ?: @YES boolValue]) {
        compression[(__bridge NSString *)kVTCompressionPropertyKey_PrioritizeEncodingSpeedOverQuality] = @YES;
    }
    // RequireHardware implies EnableHardware. For a software-only attempt set
    // only EnableHardware=NO, never an ambiguous pair of selector keys.
    NSDictionary *specification = hardware
        ? @{(__bridge NSString *)kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder:@YES}
        : @{(__bridge NSString *)kVTVideoEncoderSpecification_EnableHardwareAcceleratedVideoEncoder:@NO};
    return @{AVVideoCodecKey:[args[@"codec"] isEqual:@"hevc"] ? AVVideoCodecTypeHEVC : AVVideoCodecTypeH264,
             AVVideoWidthKey:@(size.width), AVVideoHeightKey:@(size.height),
             AVVideoCompressionPropertiesKey:compression, AVVideoEncoderSpecificationKey:specification};
}

// Keep both tracks moving. A full writer input can require samples from the other
// track before it becomes ready again. Only one decoded sample is held per append.
static NSString *EncodeTracks(AVAssetReader *reader, AVAssetWriter *writer, AVAssetTrack *video,
                              AVAssetTrack *audio, Object args, BOOL hardware) {
    NSArray *tracks = audio ? @[video,audio] : @[video];
    NSDictionary *decode[] = {
        @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)},
        @{AVFormatIDKey:@(kAudioFormatLinearPCM)}
    };
    NSDictionary *encode[] = {
        VideoSettings(args,video.naturalSize,hardware),
        @{AVFormatIDKey:@(kAudioFormatMPEG4AAC),AVNumberOfChannelsKey:@2,AVSampleRateKey:@48000,AVEncoderBitRateKey:@128000}
    };
    NSMutableArray<AVAssetReaderTrackOutput *> *sources = [NSMutableArray array];
    NSMutableArray<AVAssetWriterInput *> *sinks = [NSMutableArray array];
    for (NSUInteger i=0; i<tracks.count; i++) {
        AVAssetTrack *track = tracks[i];
        AVAssetReaderTrackOutput *source = [AVAssetReaderTrackOutput assetReaderTrackOutputWithTrack:track outputSettings:decode[i]];
        source.alwaysCopiesSampleData = NO;
        if (![writer canApplyOutputSettings:encode[i] forMediaType:track.mediaType]) return @"Unsupported encoder settings";
        AVAssetWriterInput *sink = [AVAssetWriterInput assetWriterInputWithMediaType:track.mediaType outputSettings:encode[i]];
        if (!i) sink.transform = video.preferredTransform;
        if (![reader canAddOutput:source] || ![writer canAddInput:sink]) return @"Unsupported media settings";
        [reader addOutput:source];
        [writer addInput:sink];
        [sources addObject:source];
        [sinks addObject:sink];
    }
    if (![reader startReading] || ![writer startWriting]) {
        return reader.error.localizedDescription ?: writer.error.localizedDescription ?: @"Could not start encoder";
    }
    [writer startSessionAtSourceTime:kCMTimeZero];
    BOOL finished[2] = {NO, !audio};
    double lastProgress = NSProcessInfo.processInfo.systemUptime;
    while (!finished[0] || !finished[1]) @autoreleasepool {
        BOOL progress = NO;
        for (NSUInteger i=0; i<tracks.count; i++) {
            if (finished[i] || !sinks[i].readyForMoreMediaData) continue;
            CMSampleBufferRef sample = [sources[i] copyNextSampleBuffer];
            if (!sample) {
                finished[i] = YES;
                [sinks[i] markAsFinished];
            } else {
                BOOL accepted;
                @try { accepted = [sinks[i] appendSampleBuffer:sample]; }
                @finally { CFRelease(sample); }
                if (!accepted) return writer.error.localizedDescription ?: @"Encoder rejected sample";
            }
            progress = YES;
        }
        double now = NSProcessInfo.processInfo.systemUptime;
        if (reader.status == AVAssetReaderStatusFailed || writer.status == AVAssetWriterStatusFailed || now-lastProgress > 60) {
            return reader.error.localizedDescription ?: writer.error.localizedDescription ?: @"Encoder stalled";
        }
        if (progress) lastProgress = now;
        else CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.0001,true);
    }
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [writer finishWritingWithCompletionHandler:^{ dispatch_semaphore_signal(done); }];
    if (dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,60*NSEC_PER_SEC))) {
        return @"Finalization timeout";
    }
    if (writer.status != AVAssetWriterStatusCompleted) return writer.error.localizedDescription ?: @"Transcode failed";
    return nil;
}

static NSString *Encode(AVAsset *asset, AVAssetTrack *video, AVAssetTrack *audio, Object args, NSURL *temporary, BOOL hardware) {
    NSError *error = nil;
    AVAssetReader *reader = [[AVAssetReader alloc] initWithAsset:asset error:&error];
    if (!reader) return error.localizedDescription ?: @"Cannot read asset";
    AVAssetWriter *writer = [[AVAssetWriter alloc] initWithURL:temporary fileType:AVFileTypeMPEG4 error:&error];
    if (!writer) return error.localizedDescription ?: @"Cannot create writer";
    @try { return EncodeTracks(reader,writer,video,audio,args,hardware); }
    @finally {
        // This runs on AVFoundation exceptions as well as reported failures.
        if (reader.status == AVAssetReaderStatusReading) [reader cancelReading];
        if (writer.status == AVAssetWriterStatusWriting) [writer cancelWriting];
    }
}

typedef NSString *(^EncodeAttempt)(NSURL *, BOOL);

// AVFoundation may throw for an unsupported setting. Keep the exception, the
// fresh writer URL, and any cleanup within the lifetime of a single attempt.
static Object WriteTranscode(Object args, BOOL allowSoftware, EncodeAttempt attempt) {
    NSString *path = args[@"output"];
    if (!path.isAbsolutePath || [NSFileManager.defaultManager fileExistsAtPath:path]) return Failure(@"Expected new absolute output path");
    if (![@[@"h264",@"hevc"] containsObject:args[@"codec"] ?: @""]) return Failure(@"Expected h264 or hevc");
    NSInteger bitrate = [args[@"bitrate"] ?: @6000000 integerValue];
    if (bitrate < 64000 || bitrate > 200000000) return Failure(@"Invalid bitrate");

    NSString *hardwareError = nil;
    for (BOOL hardware = YES;; hardware = NO) {
        NSString *name = [NSUUID.UUID.UUIDString stringByAppendingPathExtension:@"mp4"];
        NSURL *temp = [NSURL fileURLWithPath:[path.stringByDeletingLastPathComponent stringByAppendingPathComponent:name]];
        @try {
            NSString *error = nil;
            @try { error = attempt(temp,hardware); }
            @catch (NSException *exception) { error = exception.reason ?: @"Unsupported encoder settings"; }
            if (!error) {
                // No-overwrite publication remains atomic even if a competitor
                // creates the destination after the initial existence check.
                if (link(temp.fileSystemRepresentation,path.fileSystemRepresentation)) return Failure(@"Cannot publish completed video");
                return @{@"output":path, @"codec":args[@"codec"], @"hardware":@(hardware)};
            }
            if (!allowSoftware) return Failure(error);
            if (!hardware) return Failure([NSString stringWithFormat:@"Hardware: %@; software: %@",hardwareError,error]);
            hardwareError = error;
        } @finally { [NSFileManager.defaultManager removeItemAtURL:temp error:NULL]; }
    }
}

Object BNKTranscode(AVAsset *asset, AVAssetTrack *video, AVAssetTrack *audio, Object args) {
#if defined(__x86_64__)
    const BOOL allowSoftware = YES;
#else
    const BOOL allowSoftware = NO;
#endif
    return WriteTranscode(args,allowSoftware,^NSString *(NSURL *temp, BOOL hardware) {
        return Encode(asset,video,audio,args,temp,hardware);
    });
}
