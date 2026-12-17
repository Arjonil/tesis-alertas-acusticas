#include <inttypes.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>

#include "driver/i2s_std.h"
#include "esp_err.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#include "acustica.h"
#include "model_weights.h"

#ifdef CONFIG_TESIS_CRY_AUGMENTED
#include "llanto_reforzado.h"
#define INFERENCE_TASK_STACK 14336
#else
#define INFERENCE_TASK_STACK 12288
#endif

#ifdef CONFIG_TESIS_WIFI
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_wifi.h"
#include "freertos/queue.h"
#include "nvs_flash.h"
#endif

#define BCLK_GPIO GPIO_NUM_4
#define WS_GPIO GPIO_NUM_5
#define DATA_GPIO GPIO_NUM_6
#define COOLDOWN_WINDOWS 3

static const char *TAG = "acustica";
static const char *labels[AC_CLASSES] = {"contraste", "grito", "llanto"};
static float window[AC_RATE];

#ifdef CONFIG_TESIS_WIFI
typedef struct {
    int label;
    float score;
    uint32_t sequence;
} alert_t;

static QueueHandle_t alerts;
static uint32_t boot_nonce[2];

static void wifi_events(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        const esp_err_t result = esp_wifi_connect();
        if (result != ESP_OK) {
            ESP_LOGW(TAG, "Wi-Fi: %s", esp_err_to_name(result));
        }
    }
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        ESP_LOGI(TAG, "IP del nodo: " IPSTR, IP2STR(&event->ip_info.ip));
    }
}

static void send_alerts(void *arg)
{
    (void)arg;
    const esp_http_client_config_t config = {
        .url = CONFIG_TESIS_HTTP_URL,
        .method = HTTP_METHOD_POST,
        .timeout_ms = 2500,
        .disable_auto_redirect = true,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) {
        ESP_LOGE(TAG, "No se pudo iniciar el cliente HTTP.");
        vTaskDelete(NULL);
        return;
    }
    esp_http_client_set_header(client, "Content-Type", "application/json");
    esp_http_client_set_header(client, "Authorization", "Bearer " CONFIG_TESIS_HTTP_TOKEN);
    for (;;) {
        alert_t event;
        if (xQueueReceive(alerts, &event, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        char event_id[32];
        snprintf(event_id, sizeof(event_id), "%d-%08" PRIx32 "%08" PRIx32 "-%08" PRIx32,
            CONFIG_TESIS_NODE, boot_nonce[0], boot_nonce[1], event.sequence);
        char body[224];
        const int length = snprintf(body, sizeof(body),
            "{\"nodo\":\"esp32-%d\",\"zona\":\"zona-%d\",\"categoria\":\"%s\","
            "\"score\":%.4f,\"origen_modelo\":\"%s\",\"id_emision\":\"%s\"}",
            CONFIG_TESIS_NODE, CONFIG_TESIS_NODE, labels[event.label], event.score, MODEL_ORIGIN, event_id);
        if (length < 0 || length >= (int)sizeof(body)) {
            ESP_LOGE(TAG, "El mensaje de alerta excede el espacio reservado.");
            continue;
        }
        const esp_err_t set = esp_http_client_set_post_field(client, body, length);
        if (set != ESP_OK) {
            ESP_LOGW(TAG, "No se pudo preparar la alerta: %s", esp_err_to_name(set));
            continue;
        }
        ESP_LOGI(TAG, "EMISION %s %s zona-%d", event_id, labels[event.label], CONFIG_TESIS_NODE);
        const esp_err_t sent = esp_http_client_perform(client);
        const int status = sent == ESP_OK ? esp_http_client_get_status_code(client) : 0;
        if (status != 201) {
            ESP_LOGW(TAG, "Alerta sin confirmación HTTP (%s, estado %d).", esp_err_to_name(sent), status);
        } else {
            ESP_LOGI(TAG, "Alerta confirmada por el panel.");
        }
    }
}

static void start_wifi(void)
{
    esp_err_t status = nvs_flash_init();
    if (status == ESP_ERR_NVS_NO_FREE_PAGES || status == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        status = nvs_flash_init();
    }
    ESP_ERROR_CHECK(status);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_netif_create_default_wifi_sta() ? ESP_OK : ESP_FAIL);
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_events, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_events, NULL));
    wifi_config_t wifi = {
        .sta = {
            .ssid = CONFIG_TESIS_WIFI_SSID,
            .password = CONFIG_TESIS_WIFI_PASSWORD,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_fill_random(boot_nonce, sizeof(boot_nonce));
    alerts = xQueueCreate(8, sizeof(alert_t));
    ESP_ERROR_CHECK(alerts ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(xTaskCreate(send_alerts, "envio_alertas", 6144, NULL, 4, NULL)
        == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}
#endif

#ifdef CONFIG_TESIS_CAPTURE_MIC
static i2s_chan_handle_t start_microphone(void)
{
    i2s_chan_handle_t rx;
    i2s_chan_config_t channel = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_AUTO, I2S_ROLE_MASTER);
    channel.dma_desc_num = 8;
    channel.dma_frame_num = 256;
    ESP_ERROR_CHECK(i2s_new_channel(&channel, NULL, &rx));
    const i2s_std_config_t config = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(AC_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
            I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = BCLK_GPIO,
            .ws = WS_GPIO,
            .dout = I2S_GPIO_UNUSED,
            .din = DATA_GPIO,
        },
    };
    ESP_ERROR_CHECK(i2s_channel_init_std_mode(rx, &config));
    ESP_ERROR_CHECK(i2s_channel_enable(rx));
    return rx;
}

static void capture_microphone(void)
{
    i2s_chan_handle_t rx = start_microphone();
    int32_t raw[512];
#ifdef CONFIG_TESIS_CRY_AUGMENTED
    float input[AC_CRY_FEATURES];
    unsigned cry_history = 0;
#else
    float input[AC_FEATURES];
#endif
    const float threshold = CONFIG_TESIS_MIN_SCORE_PERCENT / 100.0f;
    size_t used = 0;
    float peak = 0.0f;
    unsigned since_alert = COOLDOWN_WINDOWS;
#ifdef CONFIG_TESIS_WIFI
    uint32_t sequence = 0;
#endif
    for (;;) {
        size_t bytes = 0;
        const esp_err_t result = i2s_channel_read(rx, raw, sizeof(raw), &bytes, 1000);
        if (result != ESP_OK || bytes == 0 || bytes % (2 * sizeof(int32_t))) {
            ESP_LOGW(TAG, "Lectura I2S incompleta (%s).", esp_err_to_name(result));
            used = 0;
            peak = 0.0f;
#ifdef CONFIG_TESIS_CRY_AUGMENTED
            cry_history = 0;
#endif
            continue;
        }
        for (size_t index = 0; index < bytes / sizeof(int32_t); index += 2) {
            // L/R conectado a GND. El slot izquierdo contiene los 24 bits útiles.
            const int32_t aligned = raw[index] - (raw[index] & 255);
            const float sample = aligned / 2147483648.0f;
            peak = fmaxf(peak, fabsf(sample));
            window[used++] = sample;
            if (used != AC_RATE) {
                continue;
            }
            if (since_alert < COOLDOWN_WINDOWS) {
                ++since_alert;
            }
            float score = 0.0f;
            int label = 0;
#ifdef CONFIG_TESIS_CRY_AUGMENTED
            float cry_score = 0.0f;
            bool alert_ready = false;
            if (peak >= AC_MIN_PEAK) {
                ac_cry_features(window, input);
                label = ac_predict(input, MODEL_WEIGHTS, MODEL_BIAS, &score);
                alert_ready = ac_cry_apply(input, threshold, &cry_history, &label, &score, &cry_score);
            } else {
                cry_history = (cry_history << 1) & AC_CRY_HISTORY_MASK;
            }
            ESP_LOGI(TAG, "I2S pico=%.5f clase=%s score=%.3f modelo=%s llanto_reforzado=%.3f listo=%s",
                peak, labels[label], score, MODEL_ORIGIN, cry_score, alert_ready ? "si" : "no");
#else
            if (peak >= AC_MIN_PEAK) {
                ac_features(window, input);
                label = ac_predict(input, MODEL_WEIGHTS, MODEL_BIAS, &score);
            }
            ESP_LOGI(TAG, "I2S pico=%.5f clase=%s score=%.3f modelo=%s",
                peak, labels[label], score, MODEL_ORIGIN);
            const bool alert_ready = label != 0 && score >= threshold;
#endif
            if (alert_ready && since_alert == COOLDOWN_WINDOWS) {
                since_alert = 0;
                ESP_LOGI(TAG, "Alerta %s zona-%d", labels[label], CONFIG_TESIS_NODE);
#ifdef CONFIG_TESIS_WIFI
                const alert_t alert = {.label = label, .score = score, .sequence = ++sequence};
                if (xQueueSend(alerts, &alert, 0) != pdTRUE) {
                    ESP_LOGW(TAG, "Cola de envío llena. Alerta sin enviar.");
                }
#endif
            }
            used = 0;
            peak = 0.0f;
        }
    }
}

#endif

static void inference_task(void *arg)
{
    (void)arg;
    float input[AC_FEATURES];
    for (unsigned pattern = 0; pattern < AC_CLASSES; ++pattern) {
        ac_test_signal(pattern, window);
        ac_features(window, input);
        float score;
        const int label = ac_predict(input, MODEL_WEIGHTS, MODEL_BIAS, &score);
        ESP_LOGI(TAG, "AUTOPRUEBA SINTETICA %u | clase=%s score=%.3f modelo=%s",
            pattern + 1, labels[label], score, MODEL_ORIGIN);
    }
#ifdef CONFIG_TESIS_CAPTURE_MIC
    capture_microphone();
#else
    ESP_LOGI(TAG, "Autoprueba terminada. Captura I2S desactivada en menuconfig.");
#endif
    vTaskDelete(NULL);
}

void app_main(void)
{
    ESP_LOGI(TAG, "Nodo %d | GPIO SCK=4 WS=5 SD=6 | modelo=%s", CONFIG_TESIS_NODE, MODEL_ORIGIN);
#ifdef CONFIG_TESIS_CRY_AUGMENTED
    ESP_LOGI(TAG, "Llanto reforzado activo (prueba de banco)");
#endif
#ifdef CONFIG_TESIS_WIFI
    start_wifi();
#endif
    ESP_ERROR_CHECK(xTaskCreate(inference_task, "nodo_acustico", INFERENCE_TASK_STACK, NULL, 5, NULL)
        == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}
