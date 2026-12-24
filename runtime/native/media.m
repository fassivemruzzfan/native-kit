#import "host.h"
#import <AVFoundation/AVFoundation.h>
#import <VideoToolbox/VideoToolbox.h>
#import <CoreText/CoreText.h>
#include <sys/stat.h>

static NSURL *Input(NSString *path) {
    struct stat info;
    if (!path.isAbsolutePath || stat(path.fileSystemRepresentation,&info) || !S_ISREG(info.st_mode)) return nil;
    return [NSURL fileURLWithPath:path];
}
static CGImageSourceRef Source(NSURL *url) {
    return CGImageSourceCreateWithURL((__bridge CFURLRef)url,
        (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCache:@NO});
}
static Object ImageInfo(CGImageSourceRef source) {
    NSDictionary *p = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source,0,NULL));
    NSNumber *w = p[(__bridge NSString *)kCGImagePropertyPixelWidth];
    NSNumber *h = p[(__bridge NSString *)kCGImagePropertyPixelHeight];
    if (!w || !h) return Failure(@"Cannot probe image");
    return @{@"type":@"image", @"width":w, @"height":h, @"frames":@(CGImageSourceGetCount(source)),
        @"format":(__bridge NSString *)CGImageSourceGetType(source) ?: @"unknown"};
}
static NSData *Thumbnail(NSURL *url, NSNumber *size) {
    CGImageSourceRef source = Source(url);
    if (!source) return nil;
    Object info = ImageInfo(source);
    CGImageRef image = NULL;
    if (!info[@"error"] && [info[@"width"] doubleValue]*[info[@"height"] doubleValue] <= 100000000) {
        NSDictionary *options = @{
            (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways:@YES,
            (__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform:@YES,
            (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize:size
        };
        image = CGImageSourceCreateThumbnailAtIndex(source,0,(__bridge CFDictionaryRef)options);
    }
    CFRelease(source);
    if (!image) return nil;
    NSMutableData *bytes = [NSMutableData data];
    CGImageDestinationRef dest = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)bytes,
        (__bridge CFStringRef)UTTypeJPEG.identifier,1,NULL);
    BOOL ok = NO;
    if (dest) {
        NSDictionary *options = @{(__bridge NSString *)kCGImageDestinationLossyCompressionQuality:@0.85};
        CGImageDestinationAddImage(dest,image,(__bridge CFDictionaryRef)options);
        ok = CGImageDestinationFinalize(dest);
        CFRelease(dest);
    }
    CGImageRelease(image);
    return ok ? bytes : nil;
}
static Object Batch(Object args) {
    NSString *directory = args[@"directory"];
    if (!directory.isAbsolutePath) return Failure(@"Expected absolute directory");
    NSArray *paths = args[@"paths"];
    NSMutableArray *outputs = [NSMutableArray array];
    for (NSUInteger i=0; i<paths.count; i++) @autoreleasepool {
        NSURL *url = Input(paths[i]);
        NSData *bytes = url ? Thumbnail(url,args[@"maxSize"] ?: @320) : nil;
        NSString *dest = [directory stringByAppendingPathComponent:[NSString stringWithFormat:@"%04lu.jpg",(unsigned long)i]];
        NSError *error = nil;
        if (!bytes || ![bytes writeToFile:dest options:NSDataWritingWithoutOverwriting error:&error]) {
            for (NSString *created in outputs) [NSFileManager.defaultManager removeItemAtPath:created error:nil];
            return Failure(error.localizedDescription ?: @"Cannot decode thumbnail");
        }
        [outputs addObject:dest];
    }
    return @{@"paths":outputs};
}

static void Label(CGContextRef context, CGFloat x, CGFloat y, NSString *text) {
    NSAttributedString *label = [[NSAttributedString alloc] initWithString:text attributes:@{
        NSFontAttributeName:[NSFont monospacedDigitSystemFontOfSize:12 weight:NSFontWeightMedium],
        NSForegroundColorAttributeName:NSColor.whiteColor}];
    CTLineRef line = CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)label);
    CGContextSetTextPosition(context,x,y);
    CTLineDraw(line,context);
    CFRelease(line);
}

// Short, unscaled H.264 seeks can decode from the preceding sync sample. Bound
// the dependency walk and fall back to the image generator for general timelines.
static CGImageRef CopyFrame(AVAsset *asset, AVAssetTrack *video, CMTime requested) {
    if (!video.canProvideSampleCursors || !CGAffineTransformIsIdentity(video.preferredTransform)) return NULL;
    AVAssetTrackSegment *segment = [video segmentForTrackTime:requested];
    if (!segment || segment.empty) return NULL;
    CMTimeMapping mapping = segment.timeMapping;
    CMTime source = CMTimeMapTimeFromRangeToRange(requested, mapping.target, mapping.source);
    if (!CMTIME_IS_NUMERIC(source)) return NULL;
    AVSampleCursor *target = [video makeSampleCursorWithPresentationTimeStamp:source];
    if (!target || CMTimeCompare(target.presentationTimeStamp,source)) return NULL;
    AVSampleCursor *cursor = [target copy];
    int dependencies = 0;
    while (!cursor.currentSampleSyncInfo.sampleIsFullSync) {
        if (++dependencies > 60 || [cursor stepInDecodeOrderByCount:-1] != -1) return NULL;
    }
    CMVideoFormatDescriptionRef format = [cursor copyCurrentSampleFormatDescription];
    if (!format) return NULL;
    VTDecompressionSessionRef decoder = NULL;
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(format);
    if (CMFormatDescriptionGetMediaSubType(format) == kCMVideoCodecType_H264 &&
        size.width == video.naturalSize.width && size.height == video.naturalSize.height) {
        NSDictionary *settings = @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_32BGRA)};
        VTDecompressionSessionCreate(NULL,format,NULL,(__bridge CFDictionaryRef)settings,NULL,&decoder);
    }
    CFRelease(format);
    if (!decoder) return NULL;
    AVSampleBufferGenerator *samples = [[AVSampleBufferGenerator alloc] initWithAsset:asset timebase:nil];
    __block CGImageRef pixels = NULL;
    for (int i=0; i<=dependencies; i++) @autoreleasepool {
        AVSampleBufferRequest *request = [[AVSampleBufferRequest alloc] initWithStartCursor:cursor];
        request.maxSampleCount = 1;
        CMSampleBufferRef sample = [samples createSampleBufferForRequest:request error:nil];
        if (!sample) break;
        BOOL last = i == dependencies;
        VTDecodeFrameFlags flags = last ? 0 : kVTDecodeFrame_DoNotOutputFrame | kVTDecodeFrame_EnableAsynchronousDecompression;
        OSStatus status = VTDecompressionSessionDecodeFrameWithOutputHandler(decoder,sample,flags,NULL,
            ^(OSStatus error, VTDecodeInfoFlags info, CVImageBufferRef buffer, CMTime pts, CMTime duration) {
                (void)info;
                (void)duration;
                if (last && !error && buffer && CMTimeCompare(pts,source) == 0)
                    VTCreateCGImageFromCVPixelBuffer(buffer,NULL,&pixels);
            });
        CFRelease(sample);
        if (status || last || [cursor stepInDecodeOrderByCount:1] != 1) break;
    }
    VTDecompressionSessionWaitForAsynchronousFrames(decoder);
    VTDecompressionSessionInvalidate(decoder);
    CFRelease(decoder);
    return pixels;
}

static Object Frames(AVAsset *asset, AVAssetTrack *video, Object args, CGSize display, float fps, double duration) {
    NSArray *selected = args[@"seconds"] ?: args[@"frames"];
    NSUInteger count = selected ? selected.count : [args[@"count"] ?: @12 unsignedIntegerValue];
    NSUInteger columns = MIN(count,[args[@"columns"] ?: @4 unsignedIntegerValue]);
    NSUInteger rows = (count+columns-1)/columns;
    if (args[@"frames"] && fps <= 0) return Failure(@"Missing nominal frame rate");
    double edge = [args[@"maxSize"] ?: (count == 1 ? @8192 : @320) doubleValue];
    double scale = MIN(1.0,edge/MAX(display.width,display.height));
    size_t w = MAX(1,ceil(display.width*scale)), h = MAX(1,ceil(display.height*scale));
    size_t tile = h + (count>1 ? 22 : 0);
    if (w*columns*tile*rows > 32000000) return Failure(@"Sheet exceeds 32 megapixels");
    NSMutableArray<NSValue *> *times = [NSMutableArray array];
    for (NSUInteger i=0; i<count; i++) {
        double second = selected ? [selected[i] doubleValue] : duration*(i+0.5)/count;
        if (args[@"frames"]) second /= fps;
        if (!isfinite(second) || second < 0 || second >= duration) return Failure(@"Frame outside clip");
        [times addObject:[NSValue valueWithCMTime:CMTimeMakeWithSeconds(second,600000)]];
    }
    if (count == 1 && scale == 1) {
        CMTime requested = times.firstObject.CMTimeValue;
        CGImageRef pixels = CopyFrame(asset,video,requested);
        if (pixels) {
            NSString *caption = [NSString stringWithFormat:@"%.3f s", CMTimeGetSeconds(requested)];
            Object result = PNG(pixels,args[@"output"],caption);
            CGImageRelease(pixels);
            return result;
        }
    }
    AVAssetImageGenerator *generator = [AVAssetImageGenerator assetImageGeneratorWithAsset:asset];
    generator.appliesPreferredTrackTransform = YES;
    if (scale < 1) generator.maximumSize = CGSizeMake(w,h);
    generator.requestedTimeToleranceBefore = kCMTimeZero;
    generator.requestedTimeToleranceAfter = kCMTimeZero;
    NSMutableDictionary *images = [NSMutableDictionary dictionary], *actual = [NSMutableDictionary dictionary];
    NSArray *unique = [NSOrderedSet orderedSetWithArray:times].array;
    __block NSString *failure;
    dispatch_semaphore_t finished = dispatch_semaphore_create(0);
    [generator generateCGImagesAsynchronouslyForTimes:unique completionHandler:
        ^(CMTime requested, CGImageRef image, CMTime when, AVAssetImageGeneratorResult result, NSError *error) {
            @synchronized (images) {
                if (result != AVAssetImageGeneratorSucceeded || !image) failure = error.localizedDescription ?: @"Frame unavailable";
                else {
                    NSValue *key = [NSValue valueWithCMTime:requested];
                    images[key] = (__bridge id)image;
                    actual[key] = @(CMTimeGetSeconds(when));
                }
                if (images.count == unique.count || failure) dispatch_semaphore_signal(finished);
            }
        }];
    BOOL done = dispatch_semaphore_wait(finished,dispatch_time(DISPATCH_TIME_NOW,60*NSEC_PER_SEC)) == 0;
    if (!done) {
        [generator cancelAllCGImageGeneration];
        return Problem(@"timeout",@"Frame timeout");
    }
    @synchronized (images) {
        if (failure) return Failure(failure);
    }
    CGImageRef single = (__bridge CGImageRef)images[times.firstObject];
    if (count == 1) return PNG(single,args[@"output"],[NSString stringWithFormat:@"%.3f s",[actual[times.firstObject] doubleValue]]);
    CGColorSpaceRef color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef context = CGBitmapContextCreate(NULL,w*columns,tile*rows,8,0,color,(CGBitmapInfo)kCGImageAlphaNoneSkipLast);
    CGColorSpaceRelease(color);
    if (!context) return Failure(@"Cannot allocate contact sheet");
    CGContextSetRGBFillColor(context,0.06,0.06,0.08,1);
    CGContextFillRect(context,CGRectMake(0,0,w*columns,tile*rows));
    NSMutableArray *labels = [NSMutableArray array];
    for (NSUInteger i=0; i<count; i++) {
        CGFloat x = i%columns*w, y = (rows-1-i/columns)*tile;
        CGImageRef image = (__bridge CGImageRef)images[times[i]];
        CGContextDrawImage(context,CGRectMake(x,y+22,w,h),image);
        NSString *label = [NSString stringWithFormat:@"%.3f s",[actual[times[i]] doubleValue]];
        Label(context,x+5,y+6,label);
        [labels addObject:label];
    }
    CGImageRef sheet = CGBitmapContextCreateImage(context);
    CGContextRelease(context);
    Object output = PNG(sheet,args[@"output"],[labels componentsJoinedByString:@", "]);
    CGImageRelease(sheet);
    return output;
}

Object MediaCall(NSString *name, Object args) {
    if ([name isEqual:@"image_thumbnails"]) return Batch(args);
    NSURL *url = Input(args[@"path"]);
    if (!url) return Failure(@"Expected an absolute regular file path");
    if ([name isEqual:@"media_probe"]) {
        CGImageSourceRef image = Source(url);
        if (image) {
            Object info = ImageInfo(image);
            CFRelease(image);
            if (!info[@"error"]) return info;
        }
    }
    if ([name isEqual:@"film_frames"] || [name isEqual:@"media_transcode"]) {
        // Initialize the decoder registry while AVFoundation reads the track table.
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
                (void)VTIsHardwareDecodeSupported(kCMVideoCodecType_H264);
            });
        });
    }
    AVURLAsset *asset = [AVURLAsset URLAssetWithURL:url options:@{AVURLAssetPreferPreciseDurationAndTimingKey:@YES}];
    __block NSArray *videos, *audio;
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_enter(group);
    [asset loadTracksWithMediaType:AVMediaTypeVideo completionHandler:^(NSArray *tracks, NSError *error) {
        (void)error;
        videos = tracks;
        dispatch_group_leave(group);
    }];
    dispatch_group_enter(group);
    [asset loadTracksWithMediaType:AVMediaTypeAudio completionHandler:^(NSArray *tracks, NSError *error) {
        (void)error;
        audio = tracks;
        dispatch_group_leave(group);
    }];
    if (dispatch_group_wait(group,dispatch_time(DISPATCH_TIME_NOW,15*NSEC_PER_SEC))) return Failure(@"Track load timeout");
    if (!audio || !videos) return Failure(@"Cannot load tracks");
    AVAssetTrack *video = videos.firstObject;
    if (!video || asset.hasProtectedContent) return Failure(@"Missing or protected video track");
    double duration = CMTimeGetSeconds(asset.duration);
    CGSize size = CGSizeApplyAffineTransform(video.naturalSize,video.preferredTransform);
    size.width = fabs(size.width);
    size.height = fabs(size.height);
    if (!(duration>0 && isfinite(duration) && size.width>=1 && size.height>=1 && size.width*size.height<=100000000))
        return Failure(@"Invalid or oversized video");
    if ([name isEqual:@"film_frames"]) return Frames(asset,video,args,size,video.nominalFrameRate,duration);
    if ([name isEqual:@"media_transcode"]) return BNKTranscode(asset,video,audio.firstObject,args);
    CMFormatDescriptionRef format = (__bridge CMFormatDescriptionRef)video.formatDescriptions.firstObject;
    FourCharCode code = format ? CFSwapInt32HostToBig(CMFormatDescriptionGetMediaSubType(format)) : 0;
    return @{@"type":@"video", @"width":@(size.width), @"height":@(size.height), @"duration":@(duration),
        @"fps":@(video.nominalFrameRate), @"codec":Text(&code,4) ?: @"unknown",
        @"audioTracks":@(audio.count)};
}
