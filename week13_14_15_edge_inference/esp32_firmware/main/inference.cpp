// 第13周：目标端（ESP32-S3）真实推理接入
// 模型：catdog_mobilenet_v2.espdl（MobileNetV2 量化模型，ESP-DL，2.37MB，嵌入 app 分区）
// 说明：这是"目标端真实推理"，但标签集是 cat/dog，不是本周场景标签；页面/报告必须如实标注。
#include <cstdio>
#include <cstring>
#include <cstdint>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"

#include "dl_image_jpeg.hpp"

#include "catdog_classifier.hpp"

static const char *TAG = "DEV_INFER";

// EMBED_FILES 生成符号：main/models/catdog_mobilenet_v2.espdl -> _binary_catdog_mobilenet_v2_espdl_start
extern const uint8_t catdog_mobilenet_v2_espdl_start[] asm("_binary_catdog_mobilenet_v2_espdl_start");

static CatDogClassifier *s_cls = nullptr;
static bool s_inited = false;

extern "C" int dev_infer_init(void)
{
    if (s_inited) {
        return s_cls != nullptr;
    }
    s_inited = true;
    int64_t t0 = esp_timer_get_time();
    s_cls = new CatDogClassifier((const char *)catdog_mobilenet_v2_espdl_start);
    if (!s_cls || !s_cls->is_ready()) {
        ESP_LOGE(TAG, "model init failed");
        delete s_cls;
        s_cls = nullptr;
        return 0;
    }
    ESP_LOGI(TAG, "model ready in %lld ms (catdog_mobilenet_v2, ESP-DL on-device)",
             (esp_timer_get_time() - t0) / 1000);
    return 1;
}

// JPEG（摄像头原始输出）-> 软解码 RGB888 -> 目标端推理；成功返回 1
extern "C" int dev_infer_run_jpeg(const uint8_t *jpg, int jpg_len,
                                  char *label, int label_cap, float *score, int *elapsed_ms,
                                  int *decoded_w, int *decoded_h)
{
    if (!s_cls && !dev_infer_init()) {
        return 0;
    }
    if (!jpg || jpg_len <= 0) {
        return 0;
    }
    dl::image::jpeg_img_t jimg = {};
    jimg.data = (void *)jpg;
    jimg.data_len = (size_t)jpg_len;

    int64_t t0 = esp_timer_get_time();
    dl::image::img_t img = dl::image::sw_decode_jpeg(jimg, dl::image::DL_IMAGE_PIX_TYPE_RGB888);
    if (!img.data) {
        ESP_LOGE(TAG, "jpeg decode failed (%d bytes)", jpg_len);
        return 0;
    }
    auto &results = s_cls->run(img);
    int ms = (int)((esp_timer_get_time() - t0) / 1000);
    int ok = !results.empty();
    if (ok) {
        if (label && label_cap > 0) {
            snprintf(label, label_cap, "%s", results[0].cat_name);
        }
        if (score) {
            *score = results[0].score;
        }
    }
    if (decoded_w) *decoded_w = img.width;
    if (decoded_h) *decoded_h = img.height;
    if (elapsed_ms) *elapsed_ms = ms;
    heap_caps_free(img.data);
    return ok;
}

// RGB565 帧 -> 目标端推理；成功返回 1，并把标签/分数/耗时写回
extern "C" int dev_infer_run_rgb565(const uint8_t *data, int width, int height,
                                    char *label, int label_cap, float *score, int *elapsed_ms)
{
    if (!s_cls && !dev_infer_init()) {
        return 0;
    }
    if (!data || width <= 0 || height <= 0) {
        return 0;
    }
    dl::image::img_t img = {};
    img.data = (void *)data;
    img.width = (uint16_t)width;
    img.height = (uint16_t)height;
    img.pix_type = dl::image::DL_IMAGE_PIX_TYPE_RGB565LE;

    int64_t t0 = esp_timer_get_time();
    auto &results = s_cls->run(img);
    int ms = (int)((esp_timer_get_time() - t0) / 1000);
    if (results.empty()) {
        return 0;
    }
    if (label && label_cap > 0) {
        snprintf(label, label_cap, "%s", results[0].cat_name);
    }
    if (score) {
        *score = results[0].score;
    }
    if (elapsed_ms) {
        *elapsed_ms = ms;
    }
    return 1;
}
