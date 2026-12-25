#if __has_feature(address_sanitizer)
#define NK_MODE 1
#elif __has_feature(thread_sanitizer)
#define NK_MODE 2
#elif __has_feature(undefined_behavior_sanitizer)
#define NK_MODE 3
#else
#define NK_MODE 0
#endif
