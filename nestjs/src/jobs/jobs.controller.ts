import {
  Body,
  Controller,
  Get,
  HttpException,
  HttpStatus,
  Logger,
  Param,
  Post,
  Query,
  Req,
  Res,
  StreamableFile,
  UploadedFile,
  UseInterceptors,
} from '@nestjs/common';
import { FileInterceptor } from '@nestjs/platform-express';
import { ZipArchive } from 'archiver';
import type { Request, Response } from 'express';
import { createReadStream } from 'node:fs';
import { extname } from 'node:path';
import { ApiResult } from '../common/api-result.js';
import { SkipResponseWrap } from '../common/decorators/skip-response-wrap.decorator.js';
import { CreateJobDto } from './dto/create-job.dto.js';
import { JobListQueryDto } from './dto/job-list-query.dto.js';
import {
  THUMBNAIL_CONTENT_TYPES,
  VIDEO_CONTENT_TYPE,
} from './job-file.constants.js';
import { JobFilesService } from './job-files.service.js';
import type { JobDetailResponse, JobSummaryResponse } from './job.mapper.js';
import { jobUploadOptions } from './job-upload.config.js';
import { JobsService } from './jobs.service.js';
import { UploadCleanupInterceptor } from './upload-cleanup.interceptor.js';

interface ByteRange {
  start: number;
  end: number;
}

@Controller('jobs')
export class JobsController {
  private readonly logger = new Logger(JobsController.name);

  constructor(
    private readonly jobs: JobsService,
    private readonly files: JobFilesService,
  ) {}

  @Post()
  @UseInterceptors(
    UploadCleanupInterceptor,
    FileInterceptor('file', jobUploadOptions),
  )
  create(
    @Body() dto: CreateJobDto,
    @UploadedFile() file?: Express.Multer.File,
  ): Promise<ApiResult<JobDetailResponse>> {
    return this.jobs.create(dto, file);
  }

  @Get()
  list(
    @Query() query: JobListQueryDto,
  ): Promise<ApiResult<JobSummaryResponse[]>> {
    return this.jobs.list(query);
  }

  @Get(':id')
  findOne(@Param('id') id: string): Promise<ApiResult<JobDetailResponse>> {
    return this.jobs.findOne(id);
  }

  @Get(':id/clips/:clipId/stream')
  @SkipResponseWrap()
  async streamClip(
    @Param('id') id: string,
    @Param('clipId') clipId: string,
    @Req() request: Request,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const clip = await this.jobs.findClip(id, clipId);
    const filePath = this.files.resolveJobFile(id, clip.fileName);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'File klip tidak ditemukan di penyimpanan.',
    );
    const range = this.parseRange(request.headers.range, fileSize);

    response.setHeader('Accept-Ranges', 'bytes');
    response.setHeader('Content-Type', VIDEO_CONTENT_TYPE);

    if (!range) {
      response.setHeader('Content-Length', fileSize);
      return new StreamableFile(createReadStream(filePath));
    }

    response.status(HttpStatus.PARTIAL_CONTENT);
    response.setHeader(
      'Content-Range',
      `bytes ${range.start}-${range.end}/${fileSize}`,
    );
    response.setHeader('Content-Length', range.end - range.start + 1);

    return new StreamableFile(
      createReadStream(filePath, { start: range.start, end: range.end }),
    );
  }

  @Get(':id/clips/:clipId/download')
  @SkipResponseWrap()
  async downloadClip(
    @Param('id') id: string,
    @Param('clipId') clipId: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const clip = await this.jobs.findClip(id, clipId);
    const filePath = this.files.resolveJobFile(id, clip.fileName);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'File klip tidak ditemukan di penyimpanan.',
    );

    response.setHeader('Content-Type', VIDEO_CONTENT_TYPE);
    response.setHeader('Content-Length', fileSize);
    response.setHeader(
      'Content-Disposition',
      this.contentDisposition(clip.fileName),
    );

    return new StreamableFile(createReadStream(filePath));
  }

  @Get(':id/download')
  @SkipResponseWrap()
  async downloadAll(
    @Param('id') id: string,
    @Res() response: Response,
  ): Promise<void> {
    const job = await this.jobs.findClipsForDownload(id);
    const entries: Array<{ path: string; name: string }> = [];

    for (const clip of job.clips) {
      const filePath = this.files.resolveJobFile(job.id, clip.fileName);
      await this.files.assertFileExists(
        filePath,
        `File klip ${clip.fileName} tidak ditemukan di penyimpanan.`,
      );
      entries.push({
        path: filePath,
        name: `${String(clip.order).padStart(2, '0')}-${clip.fileName}`,
      });
    }

    response.setHeader('Content-Type', 'application/zip');
    response.setHeader(
      'Content-Disposition',
      this.contentDisposition(`job-${job.id}-clips.zip`),
    );

    const archive = new ZipArchive({ zlib: { level: 9 } });

    archive.on('error', (error: Error) => {
      this.logger.error(
        `Gagal membuat ZIP untuk Job ${job.id}.`,
        error instanceof Error ? error.stack : String(error),
      );
      response.destroy(error);
    });

    archive.pipe(response);

    for (const entry of entries) {
      archive.file(entry.path, { name: entry.name });
    }

    await archive.finalize();
  }

  @Get(':id/thumbnail')
  @SkipResponseWrap()
  async thumbnail(
    @Param('id') id: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const job = await this.jobs.findThumbnail(id);
    const filePath = this.files.resolveJobFile(id, job.thumbnailPath);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'Thumbnail tidak ditemukan di penyimpanan.',
    );
    const contentType =
      THUMBNAIL_CONTENT_TYPES[extname(filePath).toLowerCase()] ??
      'application/octet-stream';

    response.setHeader('Content-Type', contentType);
    response.setHeader('Content-Length', fileSize);
    response.setHeader('Cache-Control', 'public, max-age=3600');

    return new StreamableFile(createReadStream(filePath));
  }

  private parseRange(
    header: string | undefined,
    fileSize: number,
  ): ByteRange | null {
    if (!header) {
      return null;
    }

    const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim());

    if (!match || (match[1] === '' && match[2] === '')) {
      throw this.invalidRange();
    }

    let start: number;
    let end: number;

    if (match[1] === '') {
      const suffixLength = Number(match[2]);
      start = Math.max(fileSize - suffixLength, 0);
      end = fileSize - 1;
    } else {
      start = Number(match[1]);
      end = match[2] ? Math.min(Number(match[2]), fileSize - 1) : fileSize - 1;
    }

    if (
      !Number.isFinite(start) ||
      !Number.isFinite(end) ||
      start > end ||
      start >= fileSize
    ) {
      throw this.invalidRange();
    }

    return { start, end };
  }

  private invalidRange(): HttpException {
    return new HttpException(
      {
        code: 'INVALID_RANGE',
        message: 'Rentang byte yang diminta tidak valid.',
      },
      HttpStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
    );
  }

  private contentDisposition(fileName: string): string {
    const safeName = fileName.replace(/["\\\r\n]/g, '_');
    return `attachment; filename="${safeName}"`;
  }
}
