#import <Foundation/Foundation.h>
#import <IOKit/IOKitLib.h>
#import <IOKit/hidsystem/IOHIDEventSystemClient.h>
#include <string.h>
#include <math.h>

// --- AppleSMC structs ---
typedef struct {
    char major, minor, build, reserved;
    uint16_t release;
} SMCKeyData_vers_t;

typedef struct {
    uint16_t version, length;
    uint32_t cpuPLimit, gpuPLimit, memPLimit;
} SMCKeyData_pLimitData_t;

typedef struct {
    uint32_t dataSize, dataType;
    char dataAttributes;
} SMCKeyData_keyInfo_t;

typedef char SMCBytes_t[32];

typedef struct {
    uint32_t key;
    SMCKeyData_vers_t vers;
    SMCKeyData_pLimitData_t pLimitData;
    SMCKeyData_keyInfo_t keyInfo;
    char result, status, data8;
    uint32_t data32;
    SMCBytes_t bytes;
} SMCKeyData_t;

static uint32_t str2key(const char *s) {
    return ((uint32_t)(unsigned char)s[0] << 24) |
           ((uint32_t)(unsigned char)s[1] << 16) |
           ((uint32_t)(unsigned char)s[2] << 8)  |
           ((uint32_t)(unsigned char)s[3]);
}

static int read_smc_temp(io_connect_t conn, const char *key, double *out) {
    SMCKeyData_t in = {0}, outData = {0};
    size_t outSize = sizeof(outData);
    in.key = str2key(key);
    in.data8 = 9; // get key info
    if (IOConnectCallStructMethod(conn, 2, &in, sizeof(in), &outData, &outSize) != kIOReturnSuccess)
        return -1;
    if (outData.keyInfo.dataSize == 0)
        return -1;

    uint32_t dataType = outData.keyInfo.dataType;
    uint32_t dataSize = outData.keyInfo.dataSize;

    memset(&in, 0, sizeof(in));
    in.key = str2key(key);
    in.keyInfo.dataSize = dataSize;
    in.data8 = 5; // read key
    outSize = sizeof(outData);
    memset(&outData, 0, sizeof(outData));
    if (IOConnectCallStructMethod(conn, 2, &in, sizeof(in), &outData, &outSize) != kIOReturnSuccess)
        return -1;

    if (dataSize == 4 && dataType == str2key("flt ")) {
        float f = 0.0f;
        memcpy(&f, outData.bytes, 4);
        if (!isnan(f) && f > 5.0f && f < 130.0f) {
            *out = (double)f;
            return 0;
        }
    } else if (dataSize == 2 && dataType == str2key("sp78")) {
        int16_t raw = ((int16_t)(signed char)outData.bytes[0] << 8) | (uint8_t)outData.bytes[1];
        double d = raw / 256.0;
        if (d > 5.0 && d < 130.0) {
            *out = d;
            return 0;
        }
    }
    return -2;
}

// --- IOHIDEventSystemClient declarations (Apple Silicon HID thermal sensors) ---
typedef struct __IOHIDEvent *IOHIDEventRef;
typedef struct __IOHIDServiceClient *IOHIDServiceClientRef;
extern IOHIDEventSystemClientRef IOHIDEventSystemClientCreate(CFAllocatorRef allocator);
extern int IOHIDEventSystemClientSetMatching(IOHIDEventSystemClientRef client, CFDictionaryRef match);
extern CFArrayRef IOHIDEventSystemClientCopyServices(IOHIDEventSystemClientRef client);
extern IOHIDEventRef IOHIDServiceClientCopyEvent(IOHIDServiceClientRef, int64_t, int32_t, int64_t);
extern CFStringRef IOHIDServiceClientCopyProperty(IOHIDServiceClientRef service, CFStringRef property);
extern double IOHIDEventGetFloatValue(IOHIDEventRef event, int32_t field);

#define kIOHIDEventTypeTemperature 15
#define IOHIDEventFieldBase(type) ((type) << 16)

int main(void) {
    @autoreleasepool {
        NSMutableDictionary *cpuSensors = [NSMutableDictionary dictionary];
        NSMutableDictionary *gpuSensors = [NSMutableDictionary dictionary];
        NSMutableDictionary *skinSensors = [NSMutableDictionary dictionary];
        NSMutableDictionary *batterySensors = [NSMutableDictionary dictionary];

        // 1. Read AppleSMC sensors (Apple Silicon M1/M2/M3/M4 & Intel)
        io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSMC"));
        if (svc) {
            io_connect_t conn = 0;
            if (IOServiceOpen(svc, mach_task_self(), 0, &conn) == kIOReturnSuccess) {
                const char *cpuKeys[] = {
                    "Tp01","Tp05","Tp09","Tp0D","Tp0H","Tp0L","Tp0P","Tp0T",
                    "Tp1h","Tp1t","Tp1p","Tp1l","Te05","Te0L","Te0P","Te0S",
                    "Tf04","Tf09","Tf0A","Tf0B","Tf0D","Tf0E","TC0P","TC0D","TC0E",
                    NULL
                };
                const char *gpuKeys[] = {"Tg0f","Tg0j","Tg0D","Tg0L","Tg0T","TG0D","TG0P", NULL};
                const char *skinKeys[] = {"Ts0P","Ts1P","Ts0S","Ts1S","TaLP","TaRF","TW0P","TH0a","TH0b", NULL};
                const char *battKeys[] = {"TB0T","TB1T","TB2T", NULL};

                double val = 0;
                for (int i = 0; cpuKeys[i]; i++) {
                    if (read_smc_temp(conn, cpuKeys[i], &val) == 0) {
                        cpuSensors[[NSString stringWithFormat:@"SMC_%s", cpuKeys[i]]] = @(round(val * 10.0) / 10.0);
                    }
                }
                for (int i = 0; gpuKeys[i]; i++) {
                    if (read_smc_temp(conn, gpuKeys[i], &val) == 0) {
                        gpuSensors[[NSString stringWithFormat:@"SMC_%s", gpuKeys[i]]] = @(round(val * 10.0) / 10.0);
                    }
                }
                for (int i = 0; skinKeys[i]; i++) {
                    if (read_smc_temp(conn, skinKeys[i], &val) == 0) {
                        skinSensors[[NSString stringWithFormat:@"SMC_%s", skinKeys[i]]] = @(round(val * 10.0) / 10.0);
                    }
                }
                for (int i = 0; battKeys[i]; i++) {
                    if (read_smc_temp(conn, battKeys[i], &val) == 0) {
                        batterySensors[[NSString stringWithFormat:@"SMC_%s", battKeys[i]]] = @(round(val * 10.0) / 10.0);
                    }
                }
                IOServiceClose(conn);
            }
            IOObjectRelease(svc);
        }

        // 2. Read IOHIDEventSystemClient thermal sensors (works on Apple Silicon without sudo)
        NSDictionary *match = @{@"PrimaryUsagePage": @(0xff00), @"PrimaryUsage": @(5)};
        IOHIDEventSystemClientRef hidSystem = IOHIDEventSystemClientCreate(kCFAllocatorDefault);
        if (hidSystem) {
            IOHIDEventSystemClientSetMatching(hidSystem, (__bridge CFDictionaryRef)match);
            CFArrayRef services = IOHIDEventSystemClientCopyServices(hidSystem);
            if (services) {
                CFIndex count = CFArrayGetCount(services);
                for (CFIndex i = 0; i < count; i++) {
                    IOHIDServiceClientRef sc = (IOHIDServiceClientRef)CFArrayGetValueAtIndex(services, i);
                    CFStringRef prodRef = IOHIDServiceClientCopyProperty(sc, CFSTR("Product"));
                    NSString *name = prodRef ? (__bridge_transfer NSString *)prodRef : [NSString stringWithFormat:@"HID_%ld", (long)i];
                    IOHIDEventRef event = IOHIDServiceClientCopyEvent(sc, kIOHIDEventTypeTemperature, 0, 0);
                    if (event) {
                        double temp = IOHIDEventGetFloatValue(event, IOHIDEventFieldBase(kIOHIDEventTypeTemperature));
                        CFRelease(event);
                        if (!isnan(temp) && temp > 5.0 && temp < 130.0) {
                            NSNumber *rounded = @(round(temp * 10.0) / 10.0);
                            NSString *lower = [name lowercaseString];
                            if ([lower containsString:@"battery"] || [lower containsString:@"gas gauge"]) {
                                batterySensors[name] = rounded;
                            } else if ([lower containsString:@"gpu"]) {
                                gpuSensors[name] = rounded;
                            } else if ([lower containsString:@"skin"] || [lower containsString:@"palm"] ||
                                       [lower containsString:@"tdev"] || [lower containsString:@"nand"]) {
                                skinSensors[name] = rounded;
                            } else if ([lower containsString:@"tdie"] || [lower containsString:@"cpu"] ||
                                       [lower containsString:@"soc"] || [lower containsString:@"pmu"]) {
                                cpuSensors[name] = rounded;
                            } else {
                                skinSensors[name] = rounded;
                            }
                        }
                    }
                }
                CFRelease(services);
            }
            CFRelease(hidSystem);
        }

        // 3. Always read macOS NSProcessInfo thermalState (0=Nominal, 1=Fair, 2=Serious, 3=Critical)
        NSProcessInfoThermalState thermalState = [[NSProcessInfo processInfo] thermalState];
        NSArray *stateNames = @[@"Nominal", @"Fair", @"Serious", @"Critical"];
        NSString *stateName = (thermalState >= 0 && thermalState < 4) ? stateNames[thermalState] : @"Unknown";

        // Compute aggregates
        double (^maxVal)(NSDictionary *) = ^double(NSDictionary *d) {
            double m = -1.0;
            for (NSNumber *v in [d allValues]) {
                if ([v doubleValue] > m) m = [v doubleValue];
            }
            return m;
        };
        double (^avgVal)(NSDictionary *) = ^double(NSDictionary *d) {
            if ([d count] == 0) return -1.0;
            double s = 0.0;
            for (NSNumber *v in [d allValues]) s += [v doubleValue];
            return round((s / [d count]) * 10.0) / 10.0;
        };

        NSMutableDictionary *result = [NSMutableDictionary dictionary];
        result[@"thermal_state"] = @(thermalState);
        result[@"thermal_state_name"] = stateName;
        result[@"cpu_max_c"] = (cpuSensors.count > 0) ? @(maxVal(cpuSensors)) : [NSNull null];
        result[@"cpu_avg_c"] = (cpuSensors.count > 0) ? @(avgVal(cpuSensors)) : [NSNull null];
        result[@"gpu_max_c"] = (gpuSensors.count > 0) ? @(maxVal(gpuSensors)) : [NSNull null];
        result[@"skin_max_c"] = (skinSensors.count > 0) ? @(maxVal(skinSensors)) : [NSNull null];
        result[@"battery_c"] = (batterySensors.count > 0) ? @(maxVal(batterySensors)) : [NSNull null];
        result[@"sensor_count"] = @(cpuSensors.count + gpuSensors.count + skinSensors.count + batterySensors.count);
        result[@"sensors"] = @{
            @"cpu": cpuSensors,
            @"gpu": gpuSensors,
            @"skin": skinSensors,
            @"battery": batterySensors
        };

        NSError *err = nil;
        NSData *jsonData = [NSJSONSerialization dataWithJSONObject:result options:0 error:&err];
        if (jsonData) {
            NSString *jsonStr = [[NSString alloc] initWithData:jsonData encoding:NSUTF8StringEncoding];
            printf("%s\n", [jsonStr UTF8String]);
        } else {
            printf("{\"error\":\"json_encode_failed\"}\n");
            return 1;
        }
    }
    return 0;
}
