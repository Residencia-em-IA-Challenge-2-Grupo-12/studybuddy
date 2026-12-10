class CheckinPCM extends AudioWorkletProcessor {
  process(inputs) {
    const canal = inputs[0]?.[0];
    if (canal?.length) this.port.postMessage(canal);
    return true;
  }
}

registerProcessor("checkin-pcm", CheckinPCM);
