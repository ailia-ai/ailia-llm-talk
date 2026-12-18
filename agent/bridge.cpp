// Use the SDK's callback factories, so the Python bindings never depend on
// the ABI of a struct containing dozens of function pointers passed by value.
#include "ailia_speech_util.h"
#include "ailia_voice_util.h"

extern "C" int create_speech(AILIASpeech **net) {
    return ailiaSpeechCreate(net, AILIA_ENVIRONMENT_ID_AUTO, 4,
        AILIA_MEMORY_REDUCE_CONSTANT | AILIA_MEMORY_REDUCE_CONSTANT_WITH_INPUT_INITIALIZER |
        AILIA_MEMORY_REUSE_INTERSTAGE, AILIA_SPEECH_TASK_TRANSCRIBE, AILIA_SPEECH_FLAG_NONE,
        ailiaSpeechUtilGetCallback(), AILIA_SPEECH_API_CALLBACK_VERSION);
}

extern "C" int speech_text(AILIASpeech *net, unsigned index, const char **result) {
    AILIASpeechText text{};
    int status = ailiaSpeechGetText(net, &text, AILIA_SPEECH_TEXT_VERSION, index);
    if (status == 0) *result = text.text;
    return status;
}

extern "C" int create_voice(AILIAVoice **net) {
    return ailiaVoiceCreate(net, 0, 2, 11, AILIA_VOICE_FLAG_NONE,
                            ailiaVoiceUtilGetCallback(), AILIA_VOICE_API_CALLBACK_VERSION);
}
