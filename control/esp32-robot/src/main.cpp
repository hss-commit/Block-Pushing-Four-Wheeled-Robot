#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiUdp.h>

#include <errno.h>
#include <stdlib.h>
#include <string.h>

namespace {
constexpr int kDriverTx = 17;
constexpr int kDriverRx = 16;  // Optional wire from the motor board's TX.
constexpr uint16_t kControlPort = 4210;
constexpr char kPhoneHotspot[] = "Robot-Test";
constexpr long kMaxSpeed = 27;  // cm/s, sent to the driver in m/s.
constexpr uint32_t kDriveTimeout = 250;
constexpr uint32_t kMatchLimit = 90000;

WiFiUDP control;
bool networkReady = false;
bool stationMode = false;
char password[13];
bool armed = false;
bool moving = false;
bool streaming = false;
bool remoteOwner = false;
IPAddress ownerAddress;
uint16_t ownerPort = 0;
uint32_t armedAt = 0;
uint32_t motionAt = 0;
uint32_t motionMs = 0;
char console[96];
size_t consoleLength = 0;
bool discardLine = false;

void sendWheels(const int8_t (&speed)[4]) {
    char frame[48];
    snprintf(frame, sizeof(frame), "$Car:%.2f,%.2f,%.2f,%.2f!",
             speed[0] / 100.0, speed[1] / 100.0, speed[2] / 100.0, speed[3] / 100.0);
    Serial1.print(frame);
}

void stopMotion(bool disarm) {
    sendWheels({0, 0, 0, 0});
    moving = false;
    streaming = false;
    if (disarm) {
        armed = false;
    }
}

void initializeMotorType() {
    Serial1.print("$MOTOR_4CH_SET:2!");  // 310 motor.
    Serial1.flush();
    delay(300);
}

bool parseNumber(char **context, long &value) {
    const char *token = strtok_r(nullptr, " \t", context);
    if (!token) {
        return false;
    }
    char *end;
    errno = 0;
    value = strtol(token, &end, 10);
    return errno == 0 && *end == '\0';
}

bool readDriver(const char *request, const char *prefix, char *response, size_t capacity) {
    // Discard replies from older requests, including setup acknowledgments.
    for (int i = 0; i < 256 && Serial1.available(); ++i) {
        Serial1.read();
    }
    Serial1.print(request);
    const uint32_t start = millis();
    size_t length = 0;
    while (millis() - start < 80) {
        const int byte = Serial1.read();
        if (byte < 0) {
            delay(1);
        } else if (byte == '$') {
            response[0] = '$';
            length = 1;
        } else if (byte == '!' && length) {
            response[length] = '\0';
            if (strncmp(response, prefix, strlen(prefix)) == 0) {
                return true;
            }
            length = 0;
        } else if (length) {
            if (length + 1 < capacity) {
                response[length++] = byte;
            } else {
                length = 0;
            }
        }
    }
    return false;
}

// Keep driver reads off the motion path because a TX-only setup never replies.
void printDriverStatus() {
    if (moving) {
        Serial.println("ERR stop motion before reading driver status");
        return;
    }
    char response[72];
    if (readDriver("$MOTOR_4CH_READ:battery!", "$MOTOR_4CH_Battery:", response, sizeof(response))) {
        Serial.println(response);
    } else {
        Serial.println("ERR no battery reply; check the optional driver TX wire");
    }
    if (readDriver("$MOTOR_4CH_READ:encoder_20ms!", "$MOTOR_4CH_Encoder_20ms:", response, sizeof(response))) {
        Serial.println(response);
    }
    if (readDriver("$MOTOR_4CH_READ:encoder_total!", "$MOTOR_4CH_Encoder_Total:", response, sizeof(response))) {
        Serial.println(response);
    }
}

bool sameOwner(bool remote, IPAddress address, uint16_t port) {
    return remote == remoteOwner && (!remote || (address == ownerAddress && port == ownerPort));
}

void connectPhoneHotspot(const char *key) {
    control.stop();
    networkReady = false;
    stationMode = true;
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.setSleep(false);
    WiFi.begin(kPhoneHotspot, key);
}

const char *handleCommand(char *line, bool remote, IPAddress address, uint16_t port) {
    char *context = nullptr;
    const char *verb = strtok_r(line, " \t", &context);
    if (!verb) {
        return "ERR empty command";
    }
    if (strcmp(verb, "stop") == 0) {
        stopMotion(true);
        return "OK zero sent; disarmed";
    }
    if (strcmp(verb, "ping") == 0) {
        return "OK ESP32 robot UART";
    }
    if (strcmp(verb, "join-hotspot") == 0 && !remote) {
        const size_t keyLength = context ? strlen(context) : 0;
        if (armed || moving || keyLength < 8 || keyLength > 63) {
            return "ERR stop before provisioning; password must be 8 to 63 characters";
        }
        Preferences preferences;
        if (!preferences.begin("robot-wifi", false) ||
            preferences.putString("phone-key", context) != keyLength) {
            return "ERR hotspot settings could not be saved";
        }
        preferences.end();
        connectPhoneHotspot(context);
        return "OK phone hotspot settings saved";
    }
    if (strcmp(verb, "wifi") == 0 && !remote) {
        if (stationMode) {
            if (!networkReady) {
                return "ERR connecting to Robot-Test";
            }
            Serial.printf("WiFi STA: %s  IP: %s  UDP: %u\n", kPhoneHotspot,
                          WiFi.localIP().toString().c_str(), kControlPort);
            return nullptr;
        }
        if (networkReady) {
            Serial.printf("WiFi: Robot-ESP32  password: %s  IP: %s  UDP: %u\n",
                          password, WiFi.softAPIP().toString().c_str(), kControlPort);
        }
        return networkReady ? nullptr : "ERR WiFi unavailable";
    }
    if (strcmp(verb, "status") == 0 && !remote) {
        printDriverStatus();
        return nullptr;
    }
    if (strcmp(verb, "bench") == 0) {
        if (remote || moving) {
            return "ERR bench needs USB and stopped wheels";
        }
        const char *channel = strtok_r(nullptr, " \t", &context);
        if (!channel || (strcmp(channel, "A") && strcmp(channel, "D")) ||
            strtok_r(nullptr, " \t", &context)) {
            return "ERR use bench A or bench D";
        }
        // Match the imported diagnostic sequence, using the installed 310 motor type.
        armed = false;
        initializeMotorType();
        motionAt = millis();
        motionMs = 1000;
        moving = true;
        Serial1.print(*channel == 'A' ? "$Car:0.1,0,0,0!" : "$Car:0,0,0,0.1!");
        return "OK bench pulse sent";
    }
    if (strcmp(verb, "arm") == 0) {
        const char *polarity = strtok_r(nullptr, " \t", &context);
        if (moving || (polarity && strcmp(polarity, "0") && strcmp(polarity, "1")) ||
            strtok_r(nullptr, " \t", &context)) {
            return "ERR use arm, arm 0, or arm 1, while stopped";
        }
        armed = false;
        initializeMotorType();
        if (polarity) {
            Serial1.printf("$MOTOR_4CH_SET_ENCPDER_POLARITY:%s!", polarity);
            Serial1.flush();
            delay(50);
        }
        remoteOwner = remote;
        ownerAddress = address;
        ownerPort = port;
        armedAt = millis();
        armed = true;
        return "OK armed; configuration sent; wheel limit=27";
    }

    const bool drive = strcmp(verb, "drive") == 0;
    if (!drive && strcmp(verb, "wheel") != 0) {
        return "ERR use ping, arm, wheel, drive, stop, or USB status";
    }
    if (!armed || !sameOwner(remote, address, port) || (moving && !(drive && streaming))) {
        return "ERR arm from this controller and wait for any wheel test to finish";
    }
    if (drive && !remote) {
        return "ERR use wheel for USB tests";
    }

    int8_t speeds[4];
    for (auto &speed : speeds) {
        long value;
        if (!parseNumber(&context, value) || value < -kMaxSpeed || value > kMaxSpeed) {
            return "ERR expected four wheel speeds in -27..27";
        }
        speed = value;
    }
    long duration = kDriveTimeout;
    if ((!drive && (!parseNumber(&context, duration) || duration < 50 || duration > 1000)) ||
        strtok_r(nullptr, " \t", &context)) {
        return "ERR wheel A B C D MS; drive A B C D";
    }

    motionAt = millis();
    motionMs = duration;
    streaming = drive;
    moving = true;
    sendWheels(speeds);
    return "OK speed sent";
}

void pollUsb() {
    for (int i = 0; i < 32 && Serial.available(); ++i) {
        const char byte = Serial.read();
        if (byte == '\r' || byte == '\n') {
            if (discardLine) {
                discardLine = false;
            } else if (consoleLength) {
                console[consoleLength] = '\0';
                consoleLength = 0;
                const char *reply = handleCommand(console, false, IPAddress(), 0);
                if (reply) {
                    Serial.println(reply);
                }
                return;
            }
        } else if (!discardLine) {
            if (consoleLength + 1 < sizeof(console) && (byte == '\t' || (byte >= ' ' && byte <= '~'))) {
                console[consoleLength++] = byte;
            } else {
                consoleLength = 0;
                discardLine = true;
            }
        }
    }
}

void pollNetwork() {
    if (!networkReady) {
        return;
    }
    const int size = control.parsePacket();
    if (size <= 0) {
        return;
    }
    const IPAddress address = control.remoteIP();
    const uint16_t port = control.remotePort();
    char line[96];
    const char *reply = "ERR invalid packet";
    const int length = control.read(reinterpret_cast<uint8_t *>(line), sizeof(line) - 1);
    control.flush();
    if (length == size && !memchr(line, '\0', length)) {
        line[length] = '\0';
        reply = handleCommand(line, true, address, port);
    }
    control.beginPacket(address, port);
    control.print(reply);
    control.endPacket();
}

void serviceNetwork() {
    if (!stationMode) {
        return;
    }
    if (WiFi.status() == WL_CONNECTED) {
        if (!networkReady) {
            networkReady = control.begin(kControlPort);
        }
    } else if (networkReady) {
        control.stop();
        networkReady = false;
        if (armed && remoteOwner) {
            stopMotion(true);
        }
    }
}

void serviceMotion() {
    const uint32_t now = millis();
    // Active drive streams are bounded by the 250 ms packet watchdog below.
    if (armed && remoteOwner && !streaming && now - armedAt >= kMatchLimit) {
        stopMotion(true);
    } else if (moving && now - motionAt >= motionMs) {
        stopMotion(streaming);
    }
}

void startNetwork() {
    Preferences preferences;
    const bool storageReady = preferences.begin("robot-wifi", false);
    char phoneKey[64] = {};
    if (storageReady && preferences.getString("phone-key", phoneKey, sizeof(phoneKey)) >= 8) {
        preferences.end();
        connectPhoneHotspot(phoneKey);
        return;
    }
    if (storageReady && preferences.isKey("password")) {
        preferences.getString("password", password, sizeof(password));
    }
    if (strlen(password) != sizeof(password) - 1) {
        snprintf(password, sizeof(password), "%08lx%04lx", static_cast<unsigned long>(esp_random()),
                 static_cast<unsigned long>(esp_random() & 0xffff));
        if (!storageReady || preferences.putString("password", password) != sizeof(password) - 1) {
            Serial.println("ERR hotspot password could not be saved");
        }
    }
    if (storageReady) {
        preferences.end();
    }
    if (WiFi.softAP("Robot-ESP32", password) && control.begin(kControlPort)) {
        networkReady = true;
        Serial.printf("WiFi: Robot-ESP32  password: %s  IP: %s  UDP: %u\n",
                      password, WiFi.softAPIP().toString().c_str(), kControlPort);
    } else {
        Serial.println("ERR WiFi unavailable; USB commands still usable");
    }
}
}  // namespace

void setup() {
    Serial.begin(115200);
    Serial1.begin(115200, SERIAL_8N1, kDriverRx, kDriverTx);
    stopMotion(true);
    startNetwork();
    Serial.println("USB: arm [0|1] | wheel A B C D MS | bench A/D | stop | status | wifi | ping");
}

void loop() {
    serviceMotion();
    pollUsb();
    serviceMotion();
    serviceNetwork();
    pollNetwork();
    delay(1);
}
