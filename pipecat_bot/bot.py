"""Self-hosted version of the receptionist on Pipecat (no Vapi needed).

Twilio phone call -> Deepgram (speech-to-text) -> OpenAI (LLM + tools) -> Cartesia (text-to-speech).
The booking logic is shared with the Vapi server: same app/tools.py, same SQLite database.

Scaffolded with `pipecat init` (Pipecat 1.19) and adapted. Run from the repo root:
    python pipecat_bot/bot.py -t twilio -x YOUR_NGROK_HOST
"""

import os
import sys
from pathlib import Path

import aiohttp
from dotenv import load_dotenv
from loguru import logger
from pipecat.frames.frames import EndWorkerFrame, LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.cartesia.tts import CartesiaTTSService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.transports.base_transport import BaseTransport
from pipecat.workers.runner import WorkerRunner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import tools as clinic_tools  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.scheduling import now_local  # noqa: E402
from app.store import Store  # noqa: E402

load_dotenv(override=True)

SYSTEM_PROMPT = """You are Ava, the receptionist for {clinic} on a phone call. Today is {today}.
Speak in short, natural sentences: no lists, emojis or formatting, because everything is read aloud.
Ask one question at a time. Always call check_availability before offering a time, and confirm
name, date and time back to the caller before calling book_appointment. Convert relative dates
like "next Tuesday" to YYYY-MM-DD. Never give medical advice or prices; for severe pain, swelling
or bleeding, offer the earliest slot as an emergency. When the caller says goodbye, say a short
goodbye and call end_call."""


def _res(params: FunctionCallParams) -> dict:
    return params.app_resources


async def check_availability(params: FunctionCallParams, date: str):
    """List open appointment slots on a date.

    Args:
        date: The day to check, as YYYY-MM-DD.
    """
    r = _res(params)
    await params.result_callback(clinic_tools.check_availability(r["settings"], r["store"], date=date))


async def book_appointment(params: FunctionCallParams, patient_name: str, date: str, time: str,
                           service: str = "check-up", phone: str = ""):
    """Book an appointment once the caller has confirmed the details.

    Args:
        patient_name: The caller's full name.
        date: Appointment day as YYYY-MM-DD.
        time: Appointment time, e.g. "10:30 AM".
        service: One of cleaning, check-up, filling, whitening, emergency.
        phone: Caller's phone number. Leave empty to use the number they are calling from.
    """
    r = _res(params)
    phone = phone or r.get("caller") or ""
    if not phone:
        await params.result_callback("Ask the caller for their phone number first.")
        return
    await params.result_callback(clinic_tools.book_appointment(
        r["settings"], r["store"], patient_name=patient_name, phone=phone, date=date, time=time, service=service))


async def find_my_appointment(params: FunctionCallParams, phone: str = ""):
    """Look up the caller's next appointment.

    Args:
        phone: Phone number to look up. Leave empty to use the number they are calling from.
    """
    r = _res(params)
    await params.result_callback(clinic_tools.find_my_appointment(
        r["settings"], r["store"], phone=phone or r.get("caller") or ""))


async def cancel_appointment(params: FunctionCallParams, phone: str = ""):
    """Cancel the caller's next appointment after they confirm.

    Args:
        phone: Phone number of the booking. Leave empty to use the number they are calling from.
    """
    r = _res(params)
    await params.result_callback(clinic_tools.cancel_appointment(
        r["settings"], r["store"], phone=phone or r.get("caller") or ""))


async def end_call(params: FunctionCallParams):
    """End the call once the caller has said goodbye."""
    await params.result_callback({"success": True})
    await params.llm.push_frame(EndWorkerFrame())


TOOLS = [check_availability, book_appointment, find_my_appointment, cancel_appointment, end_call]


async def caller_number(call_sid: str | None) -> str | None:
    """Ask Twilio's REST API who is calling, so the bot doesn't have to ask for the number."""
    sid, token = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    if not (call_sid and sid and token):
        return None
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls/{call_sid}.json"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, auth=aiohttp.BasicAuth(sid, token)) as resp:
                return (await resp.json()).get("from") if resp.status == 200 else None
    except Exception as e:
        logger.warning(f"Could not fetch caller number: {e}")
        return None


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments, caller: str | None) -> None:
    settings = load_settings()
    store = Store(settings.db_path)
    stt = DeepgramSTTService(api_key=os.environ["DEEPGRAM_API_KEY"])
    tts = CartesiaTTSService(
        api_key=os.environ["CARTESIA_API_KEY"],
        settings=CartesiaTTSService.Settings(
            voice=os.getenv("CARTESIA_VOICE_ID") or "86e30c1d-714b-4074-a1f2-1cb6b552fb49"),
    )
    llm = OpenAILLMService(
        api_key=os.getenv("OPENAI_API_KEY"),
        settings=OpenAILLMService.Settings(
            model=os.getenv("OPENAI_MODEL") or "gpt-4.1",
            system_instruction=SYSTEM_PROMPT.format(
                clinic=settings.clinic.name, today=now_local(settings.clinic).strftime("%A, %Y-%m-%d")),
        ),
    )

    context = LLMContext(tools=TOOLS)
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(context)
    pipeline = Pipeline([transport.input(), stt, user_aggregator, llm, tts, transport.output(),
                         assistant_aggregator])
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
        app_resources={"settings": settings, "store": store, "caller": caller},
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        context.add_message({"role": "developer", "content":
                             f"Greet the caller: 'Thanks for calling {settings.clinic.name}, this is Ava. "
                             "How can I help?'"})
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        await runner.cancel()

    await runner.run()


async def bot(runner_args: RunnerArguments):
    transport = await create_transport(runner_args)
    call_data = runner_args.call_data
    caller = await caller_number(call_data.call_id) if call_data else None
    await run_bot(transport, runner_args, caller)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
