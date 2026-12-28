import argparse
import os
import signal
import threading
from pathlib import Path

from .store import Store


def main():
    parser = argparse.ArgumentParser(description='AIEC local-only application')
    parser.add_argument('mode', choices=['api', 'worker'])
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--lease-seconds', type=float, default=30)
    parser.add_argument('--shopify-credentials-file', type=Path,
                        help='Operator-only registration of the already-authorized development-store file')
    parser.add_argument('--api-profile-file', type=Path, action='append', default=[],
                        help='Operator-only protected fictional HTTPS JSON-record source profile; may be repeated')
    parser.add_argument('--mysql-profile-file', type=Path, action='append', default=[],
                        help='Operator-only protected fictional loopback MySQL source profile; may be repeated')
    parser.add_argument('--forecast-python', type=Path, help='Operator-only Python executable for the isolated CPU model environment')
    parser.add_argument('--image-python', type=Path, help='Operator-only isolated static image model Python')
    parser.add_argument('--image-assets-dir', type=Path, help='Operator-only directory of pinned image graph and processor assets')
    parser.add_argument('--emotion-python',type=Path,help='Operator-only pinned emotion NLI Python')
    parser.add_argument('--emotion-assets-dir',type=Path,help='Operator-only pinned emotion model assets')
    parser.add_argument('--meaning-python',type=Path,help='Operator-only fixed semantic NLI Python')
    parser.add_argument('--meaning-assets-dir',type=Path,help='Operator-only fixed local semantic NLI assets')
    parser.add_argument('--intent-python',type=Path,help='Operator-only pinned intent NLI model Python')
    parser.add_argument('--intent-assets-dir',type=Path,help='Operator-only fixed local intent NLI assets')
    parser.add_argument('--entity-python',type=Path,help='Operator-only pinned offline neural entity Python')
    parser.add_argument('--entity-assets-dir',type=Path,help='Operator-only fixed original GLiNER assets')
    parser.add_argument('--review-python',type=Path,help='Operator-only pinned offline CPU review classifier Python')
    parser.add_argument('--review-assets-dir',type=Path,help='Operator-only fixed review classifier assets')
    parser.add_argument('--content-python',type=Path,help='Operator-only pinned CPU image/text encoder Python')
    parser.add_argument('--content-assets-dir',type=Path,help='Operator-only fixed SigLIP2 assets')
    parser.add_argument('--text-python',type=Path,help='Operator-only fixed CPU text model Python')
    parser.add_argument('--text-assets-dir',type=Path,help='Operator-only pinned text model directory')
    parser.add_argument('--creative-font-assets-dir',type=Path,help='Operator-only directory of pinned composition fonts and licenses')
    parser.add_argument('--notification-receiver-profile',type=Path,help='Operator-only owned loopback notification interface test profile')
    parser.add_argument('--scenario-receiver-profile',type=Path,help='Operator-only protected owned loopback test receiver profile')
    parser.add_argument('--support-adapter-profile',type=Path,help='Operator-only protected signed owned loopback support fixture adapter profile')
    parser.add_argument('--product-page-fixture-profile',type=Path,help='Operator-only protected exact loopback HTTPS product-page fixture URLs and CA')
    parser.add_argument('--risk-news-fixture-profile',type=Path,help='Operator-only protected exact loopback structured risk news HTTPS URLs and CA')
    parser.add_argument('--speech-python',type=Path,help='Operator-only existing isolated speech Python')
    parser.add_argument('--speech-library',type=Path,help='Operator-only fixed existing libespeak-ng')
    parser.add_argument('--speech-data-dir',type=Path,help='Operator-only fixed existing speech data')
    parser.add_argument('--package-authority-profile',type=Path,help='Operator-only protected source export approval records;never accepted from HTTP callers')
    args = parser.parse_args()
    local_images = Path(__file__).resolve().parents[3] / '.scratch/creative'
    if (not args.image_python and not args.image_assets_dir
            and not os.getenv('AIEC_IMAGE_PYTHON') and not os.getenv('AIEC_IMAGE_ASSETS_DIR')
            and (local_images/'venv/bin/python').is_file() and (local_images/'model/model.onnx').is_file()):
        args.image_python = local_images / 'venv/bin/python'
        args.image_assets_dir = local_images / 'model'
    if args.mode == 'api':
        key_file = Path.home() / '.config/ai-ecommerce-agent/gateway.key'
        if key_file.is_file():
            os.environ.setdefault('AIEC_GATEWAY_KEY_FILE', str(key_file))
        import uvicorn
        from .api import create_app
        application=create_app(args.data_dir, args.shopify_credentials_file, args.forecast_python, args.image_python, args.image_assets_dir,args.text_python,args.text_assets_dir,args.creative_font_assets_dir,args.api_profile_file,args.mysql_profile_file,args.scenario_receiver_profile,args.support_adapter_profile,args.product_page_fixture_profile,args.notification_receiver_profile,args.risk_news_fixture_profile,content_python=args.content_python,content_assets_dir=args.content_assets_dir,review_python=args.review_python,review_assets_dir=args.review_assets_dir,entity_python=args.entity_python,entity_assets_dir=args.entity_assets_dir,intent_python=args.intent_python,intent_assets_dir=args.intent_assets_dir,meaning_python=args.meaning_python,meaning_assets_dir=args.meaning_assets_dir,emotion_python=args.emotion_python,emotion_assets_dir=args.emotion_assets_dir,speech_python=args.speech_python,speech_library=args.speech_library,speech_data_dir=args.speech_data_dir,package_authority_profile=args.package_authority_profile)
        application.state.launch_care()
        uvicorn.run(application, host='127.0.0.1', port=args.port,
                    proxy_headers=False, access_log=False)
    else:
        if args.lease_seconds < 1:
            parser.error('lease-seconds must be at least 1')
        from .worker import Worker
        from .forecast import ForecastRunner
        from .image_runner import ImageRunner
        from .text_runner import TextRunner
        from .risk_news import RiskNewsReader
        from .product_pages import PageReader
        from .emotion_transport import EmotionEncoder
        from .meaning_transport import MeaningEncoder
        from .intent_transport import IntentEncoder
        from .entity_transport import EntityEncoder
        from .review_transport import ReviewEncoder
        from .content_transport import ContentEncoder
        from .text_transport import PinnedTextProcess
        from .speech_transport import PinnedSpeechProcess
        stopped = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stopped.set())
        signal.signal(signal.SIGINT, lambda *_: stopped.set())
        Worker(Store(args.data_dir), args.lease_seconds, forecast_runner=ForecastRunner(args.forecast_python), image_runner=ImageRunner(args.image_python,args.image_assets_dir),text_runner=TextRunner(args.text_python,args.text_assets_dir),copy_transport=PinnedTextProcess(args.text_python,args.text_assets_dir),creative_font_assets_dir=args.creative_font_assets_dir,scenario_receiver_profile=args.scenario_receiver_profile,notification_receiver_profile=args.notification_receiver_profile,product_page_reader=PageReader(args.product_page_fixture_profile),risk_news_reader=RiskNewsReader(args.risk_news_fixture_profile),emotion_encoder=EmotionEncoder(args.emotion_python,args.emotion_assets_dir),meaning_encoder=MeaningEncoder(args.meaning_python,args.meaning_assets_dir),intent_encoder=IntentEncoder(args.intent_python,args.intent_assets_dir),entity_encoder=EntityEncoder(args.entity_python,args.entity_assets_dir),review_encoder=ReviewEncoder(args.review_python,args.review_assets_dir),content_encoder=ContentEncoder(args.content_python,args.content_assets_dir),speech_renderer=PinnedSpeechProcess(args.speech_python,args.speech_library,args.speech_data_dir),support_adapter_profile=args.support_adapter_profile,package_authority_profile=args.package_authority_profile).run(stopped)


if __name__ == '__main__':
    main()
